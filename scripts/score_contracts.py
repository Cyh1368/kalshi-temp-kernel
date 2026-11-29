#!/usr/bin/env python3
"""Score fitted temperature distributions on verified Kalshi event bins.

The event JSONL is produced by ``contracts.py``. Settings are read from the
numeric evaluation summary so this script reuses its frozen pre-holdout model
choices and the same fit cutoff. Contract events do not require numeric highs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np

from evaluate import _date, _features, _grid_probabilities, _season, _utc, _write_calibration_svg
from design import MIN_CONTRACT_DAYS, MIN_MARKET_DAYS
from models import (calibration_bins, date_block_bootstrap, fit_models,
                    multiclass_scores)

LOG_FLOOR = 1e-12
MODELS = ("gaussian", "pooled_kde", "conditional_kde")


def _read_jsonl(path):
    with open(path, encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _contract_probabilities(dist, forecast, bins):
    values = np.asarray([dist.integer_probabilities(forecast, b.get("lower_f"),
                                                     b.get("upper_f")) for b in bins], float)
    if np.any(~np.isfinite(values)) or np.any(values < -1e-12):
        return None, "invalid_model_probability"
    values = np.clip(values, 0, None)
    if not np.isclose(values.sum(), 1.0, atol=1e-8, rtol=0):
        return None, "bin_probability_sum_not_one"
    return values, None


def _score_probabilities(probabilities, winner_index):
    return multiclass_scores(np.asarray(probabilities, float)[None, :],
                             np.asarray([winner_index]), log_floor=LOG_FLOOR)


def _summary_for_station(summary, station):
    for item in summary.get("stations", []):
        if str(item.get("station_id")) == str(station) and item.get("status") == "scored":
            return item
    return None


def _nws_source(value):
    source = str(value or "").lower()
    return "nws" in source or "national weather service" in source


def _model_metrics(records, model):
    scored = [r for r in records if "probabilities" in r.get(model, {})]
    if not scored:
        return {"n": 0}
    return {"n": len(scored),
        "mean_log_loss": float(np.mean([r[model]["log_loss"] for r in scored])),
        "mean_brier": float(np.mean([r[model]["brier"] for r in scored])),
        "seasonal": {season: {"n": len(g),
            "mean_log_loss": float(np.mean([r[model]["log_loss"] for r in g])),
            "mean_brier": float(np.mean([r[model]["brier"] for r in g]))}
            for season in ("winter", "spring", "summer", "autumn")
            if (g := [r for r in scored if r["season"] == season])},
        "reliability": calibration_bins(
            [p for r in scored for p in r[model]["probabilities"]],
            [float(i == r["winner_index"]) for r in scored
             for i in range(len(r[model]["probabilities"]))], n_bins=10)}


def _json_safe(value):
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if isinstance(value, (float, np.floating)) and not np.isfinite(value):
        return None
    if isinstance(value, np.integer):
        return int(value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weather_jsonl")
    parser.add_argument("events_jsonl")
    parser.add_argument("evaluation_summary")
    parser.add_argument("--output-dir", default="reports/contracts")
    parser.add_argument("--holdout-start", default="2025-11-01")
    parser.add_argument("--holdout-end", default="2026-10-31")
    parser.add_argument("--seed", type=int, default=4710)
    parser.add_argument("--verified-labels", type=Path)
    args = parser.parse_args()
    from evaluate import load_weather

    weather = load_weather(args.weather_jsonl)
    by_station_day = {(r["station_id"], r["target_date"]): r for r in weather}
    event_rows = _read_jsonl(args.events_jsonl)
    eval_summary = json.loads(Path(args.evaluation_summary).read_text())
    with open(args.events_jsonl, "rb") as event_file:
        digest = hashlib.file_digest(event_file, "sha256")
    digest.update(str(eval_summary.get("run_id", "")).encode())
    if args.verified_labels:
        with args.verified_labels.open("rb") as labels:
            digest.update(hashlib.file_digest(labels, "sha256").digest())
    run_id = digest.hexdigest()[:20]
    grid = np.asarray(eval_summary["threshold_grid_f"])
    verified_labels = {}
    if args.verified_labels:
        verified_labels = {r["event_ticker"]: r["numeric_high_f"]
                           for r in _read_jsonl(args.verified_labels)
                           if r.get("event_ticker") and r.get("numeric_high_f") is not None}
    hold_start, hold_end = _date(args.holdout_start), _date(args.holdout_end)
    outdir = Path(args.output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    predictions, summaries = [], []
    grouped = defaultdict(list)
    for event in event_rows:
        try:
            d = _date(event["target_date"])
        except (KeyError, ValueError, TypeError):
            continue
        if hold_start <= d <= hold_end:
            grouped[event.get("station_id", "")].append(event)

    for station, events in sorted(grouped.items(), key=lambda x: str(x[0])):
        fitted_config = _summary_for_station(eval_summary, station)
        if not fitted_config:
            summaries.append({"station_id": station, "status": "no_numeric_model_settings"})
            continue
        fit_cutoff = _utc(fitted_config.get("first_holdout_cutoff_utc"))
        if fit_cutoff is None:
            # Backward-compatible fallback when a summary predates this field.
            cutoffs = [_utc(e.get("cutoff_utc")) for e in events if _utc(e.get("cutoff_utc"))]
            if not cutoffs:
                summaries.append({"station_id": station, "status": "missing_fit_cutoff"})
                continue
            fit_cutoff = min(cutoffs)
        train_rows = [r for r in weather if str(r["station_id"]) == str(station)
                      and _nws_source(r.get("outcome_source"))
                      and r["target_date"] < hold_start and np.isfinite(r["numeric_high_f"])
                      and r["availability_utc"] is not None and r["cutoff_utc"] is not None
                      and r["availability_utc"] <= r["cutoff_utc"]
                      and r["outcome_publication_utc"] is not None
                      and r["outcome_publication_utc"] <= fit_cutoff]
        if len(train_rows) < 20:
            summaries.append({"station_id": station, "status": "insufficient_fit_rows",
                              "fit_n": len(train_rows)})
            continue
        X_train = _features(train_rows)
        residual = np.asarray([r["numeric_high_f"] - r["forecast_high_f"] for r in train_rows])
        # Events with invalid partitions, missing weather forecasts, or unavailable
        # forecasts are excluded from model and market comparisons.
        eligible, exclusions = [], defaultdict(int)
        for event in events:
            if event.get("exclusion_reason") is not None or not event.get("winner"):
                exclusions[event.get("exclusion_reason") or "missing_winner"] += 1
                continue
            bins = event.get("bins") or []
            if not bins:
                exclusions["missing_bins"] += 1
                continue
            d = _date(event["target_date"])
            wr = by_station_day.get((station, d))
            if wr is None or not math.isfinite(wr["forecast_high_f"]):
                exclusions["missing_station_day_forecast"] += 1
                continue
            cutoff = _utc(event.get("cutoff_utc"))
            if cutoff is None or wr["availability_utc"] is None or wr["availability_utc"] > cutoff:
                exclusions["forecast_unavailable_at_cutoff"] += 1
                continue
            winner_indices = [i for i, b in enumerate(bins)
                              if b.get("market_ticker") == event.get("winner")]
            if len(winner_indices) != 1:
                exclusions["winner_bin_mismatch"] += 1
                continue
            eligible.append((event, wr, winner_indices[0]))
        if not eligible:
            summaries.append({"station_id": station, "status": "no_eligible_events",
                              "fit_n": len(train_rows), "exclusions": dict(exclusions)})
            continue
        X_eval = _features([x[1] for x in eligible])
        eval_forecasts = np.asarray([x[1]["forecast_high_f"] for x in eligible])
        fitted, diagnostics = fit_models(X_train, residual, X_eval, fitted_config["settings"],
                                         sigma_floor=0.25, seasonal_pairs=((1, 2),))
        event_prediction_rows = []
        for j, (event, wr, winner_index) in enumerate(eligible):
            d = _date(event["target_date"])
            bins = event["bins"]
            row = {"station_id": str(station), "target_date": d.isoformat(),
                   "run_id": run_id, "split": "holdout", "cohort": "settled_daily_contract",
                   "event_ticker": event["event_ticker"], "winner": event["winner"],
                   "source": event.get("source") or "unknown",
                   "season": _season(d), "bin_tickers": [b["market_ticker"] for b in bins],
                   "winner_index": winner_index, "quote_eligible": event.get("quote_exclusion_reason") is None,
                   "raw_midpoint_sum": event.get("raw_midpoint_sum")}
            for model in MODELS:
                probs, issue = _contract_probabilities(fitted[model][j], eval_forecasts[j], bins)
                if issue:
                    exclusions[issue] += 1
                    row[model] = {"exclusion_reason": issue}
                    continue
                logloss, brier = _score_probabilities(probs, winner_index)
                row[model] = {"probabilities": probs.tolist(), "log_loss": float(logloss[0]),
                              "brier": float(brier[0]),
                              "effective_neighbors": fitted[model][j].effective_neighbors}
                label = verified_labels.get(event["event_ticker"])
                if label is not None:
                    _, rps = _grid_probabilities(fitted[model][j], eval_forecasts[j], label, grid)
                    row[model]["transfer_rps"] = rps
            if not all("probabilities" in row[model] for model in MODELS):
                continue
            if event.get("quote_exclusion_reason") is None:
                market_probs = np.asarray([b["quote"]["probability"] for b in bins], float)
                if len(market_probs) == len(bins) and np.isclose(market_probs.sum(), 1.0, atol=1e-8):
                    logloss, brier = _score_probabilities(market_probs, winner_index)
                    row["market"] = {"probabilities": market_probs.tolist(),
                        "log_loss": float(logloss[0]), "brier": float(brier[0]),
                        "mean_spread": float(np.mean([b["quote"]["spread"] for b in bins]))}
                else:
                    row["market"] = {"exclusion_reason": "invalid_market_probabilities"}
            event_prediction_rows.append(row)
        predictions.extend(event_prediction_rows)
        model_metrics, market_indices = {}, []
        market_records = [r for r in event_prediction_rows if "market" in r
                          and "probabilities" in r["market"]]
        market_indices = {r["event_ticker"] for r in market_records}
        for model in MODELS:
            model_metrics[model] = _model_metrics(event_prediction_rows, model)
        _write_calibration_svg(outdir / f"{station}_contract_calibration.svg", model_metrics,
                               metric="reliability", title="Contract probability calibration")
        source_metrics = {}
        for source in sorted({r["source"] for r in event_prediction_rows}):
            subset = [r for r in event_prediction_rows if r["source"] == source]
            source_metrics[source] = {"models": {model: _model_metrics(subset, model) for model in MODELS},
                                      "paired_bootstrap": {}}
            for model in MODELS:
                numeric = [r[model]["transfer_rps"] for r in subset if "transfer_rps" in r[model]]
                source_metrics[source]["models"][model]["numeric_transfer"] = {
                    "n": len(numeric), "mean_rps": float(np.mean(numeric)) if numeric else None,
                }
            for metric in ("log_loss", "brier"):
                for a, b in (("pooled_kde", "gaussian"), ("conditional_kde", "gaussian"),
                             ("conditional_kde", "pooled_kde")):
                    paired = [r for r in subset if "probabilities" in r.get(a, {})
                              and "probabilities" in r.get(b, {})]
                    if paired:
                        source_metrics[source]["paired_bootstrap"][f"{a}_minus_{b}_{metric}"] = date_block_bootstrap(
                            [r["target_date"] for r in paired],
                            [r[a][metric] for r in paired], [r[b][metric] for r in paired],
                            block_length=7, n_boot=2000, seed=args.seed)
        scored_event_count = sum("probabilities" in r.get("gaussian", {}) for r in event_prediction_rows)
        market_summary = {"eligible_events": len(market_records),
                          "share_of_model_scored_events": len(market_records) / scored_event_count if scored_event_count else 0.0,
                          "mean_raw_midpoint_sum": (float(np.mean([r["raw_midpoint_sum"] for r in market_records]))
                                                     if market_records else None),
                          "mean_yes_spread": (float(np.mean([r["market"]["mean_spread"] for r in market_records]))
                                              if market_records else None)}
        market_summary["scores"] = {}
        if market_records:
            market_summary["scores"]["market"] = {
                "n": len(market_records),
                "mean_log_loss": float(np.mean([r["market"]["log_loss"] for r in market_records])),
                "mean_brier": float(np.mean([r["market"]["brier"] for r in market_records])),
            }
        for model in MODELS:
            paired_records = [r for r in market_records if "probabilities" in r.get(model, {})]
            if paired_records:
                market_summary["scores"][model] = {
                    "n": len(paired_records),
                    "mean_log_loss": float(np.mean([r[model]["log_loss"] for r in paired_records])),
                    "mean_brier": float(np.mean([r[model]["brier"] for r in paired_records]))}
                for metric in ("log_loss", "brier"):
                    market_summary.setdefault("paired_bootstrap", {})[f"{model}_minus_market_{metric}"] = date_block_bootstrap(
                        [r["target_date"] for r in paired_records],
                        [r[model][metric] for r in paired_records],
                        [r["market"][metric] for r in paired_records],
                        block_length=7, n_boot=2000, seed=args.seed)
        # Paired moving date-block intervals on all valid event outcomes.
        bootstrap = {}
        for metric in ("log_loss", "brier"):
            for a, b in (("pooled_kde", "gaussian"), ("conditional_kde", "gaussian"),
                         ("conditional_kde", "pooled_kde")):
                paired = [r for r in event_prediction_rows
                          if "probabilities" in r.get(a, {}) and "probabilities" in r.get(b, {})]
                if paired:
                    bootstrap[f"{a}_minus_{b}_{metric}"] = date_block_bootstrap(
                        [r["target_date"] for r in paired],
                        [r[a][metric] for r in paired], [r[b][metric] for r in paired],
                        block_length=7, n_boot=2000, seed=args.seed)
        summaries.append({"station_id": str(station), "status": "scored",
            "fit_n": len(train_rows), "event_count_in_holdout": len(events),
            "eligible_contract_events": len(event_prediction_rows),
            "market_eligible_events": len(market_records), "exclusions": dict(exclusions),
            "meets_contract_coverage": len({r["target_date"] for r in event_prediction_rows}) >= MIN_CONTRACT_DAYS,
            "meets_market_coverage": len({r["target_date"] for r in market_records}) >= MIN_MARKET_DAYS,
            "training_outcome_source": "NWS only",
            "training_source_values": sorted({str(r.get("outcome_source")) for r in train_rows}),
            "models": model_metrics, "source_specific_models": source_metrics,
            "market_benchmark": market_summary,
            "paired_bootstrap": bootstrap,
            "selected_feature_indices": diagnostics["selected_feature_indices"],
            "mean_effective_neighbors": float(np.mean(diagnostics["effective_neighbors"])),
            "log_probability_floor": LOG_FLOOR})
    summary = {"run_id": run_id, "holdout": [args.holdout_start, args.holdout_end],
               "seed": args.seed, "block_length_days": 7,
               "market_quote_policy": "pre-cutoff two-sided fresh quote supplied by contracts.py",
               "stations": summaries}
    (outdir / "summary.json").write_text(json.dumps(_json_safe(summary), indent=2, allow_nan=False))
    with (outdir / "predictions.jsonl").open("w", encoding="utf-8") as stream:
        for row in predictions:
            stream.write(json.dumps(row, allow_nan=False) + "\n")
    print(f"Wrote {len(predictions)} contract prediction rows to {outdir}")


if __name__ == "__main__":
    main()
