#!/usr/bin/env python3
"""Fit and score frozen next-day temperature models on canonical weather JSONL."""
from __future__ import annotations

import argparse
import html
import json
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np

from models import (calibration_bins, date_block_bootstrap, fit_models,
                    ranked_probability_score, tune_bandwidths)

FEATURES = ("forecast_high_f", "doy_sin", "doy_cos", "cloud_cover",
            "precip_probability", "dew_point_f")


def _date(value):
    return date.fromisoformat(str(value)[:10])


def _utc(value):
    if value in (None, ""):
        return None
    result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError(f"Timestamp must have timezone: {value}")
    return result.astimezone(timezone.utc)


def load_weather(path):
    required = {"station_id", "target_date", "cutoff_utc", "availability_utc",
                "forecast_high_f", "numeric_high_f", "outcome_publication_utc"}
    rows = []
    with open(path, encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            row = json.loads(line)
            missing = required - row.keys()
            if missing:
                raise ValueError(f"Line {line_no}: missing columns {sorted(missing)}")
            row["target_date"] = _date(row["target_date"])
            for col in ("cutoff_utc", "availability_utc", "outcome_publication_utc"):
                row[col] = _utc(row.get(col))
            for col in ("forecast_high_f", "numeric_high_f"):
                try:
                    row[col] = float(row[col])
                except (TypeError, ValueError):
                    row[col] = float("nan")
            rows.append(row)
    keys = [(r["station_id"], r["target_date"]) for r in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("Expected one row per station_id,target_date")
    return sorted(rows, key=lambda r: (str(r["station_id"]), r["target_date"]))


def _features(rows):
    cols = [[] for _ in FEATURES]
    for row in rows:
        doy = row["target_date"].timetuple().tm_yday
        values = [row["forecast_high_f"], np.sin(2 * np.pi * doy / 365.2425),
                  np.cos(2 * np.pi * doy / 365.2425)]
        for name in FEATURES[3:]:
            try:
                values.append(float(row.get(name, float("nan"))))
            except (TypeError, ValueError):
                values.append(float("nan"))
        for col, value in zip(cols, values):
            col.append(value)
    return np.asarray(cols, dtype=float).T


def _grid_probabilities(dist, forecast, observed, grid):
    middle = np.asarray([dist.integer_probabilities(forecast, v, v) for v in grid])
    p = np.r_[dist.integer_probabilities(forecast, None, grid[0] - 1), middle,
              dist.integer_probabilities(forecast, grid[-1] + 1, None)]
    p = np.clip(p, 0, None)
    p /= p.sum()
    if observed < grid[0]:
        index = 0
    elif observed > grid[-1]:
        index = len(grid) + 1
    else:
        index = int(np.searchsorted(grid, observed)) + 1
    score = float(ranked_probability_score(p[None, :], np.array([index]))[0])
    return p, score


def _quantile(dist, forecast, q):
    lo, hi = forecast - 100, forecast + 100
    for _ in range(70):
        mid = (lo + hi) / 2
        if dist.cdf(mid - forecast) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _season(d):
    return {12: "winter", 1: "winter", 2: "winter", 3: "spring", 4: "spring",
            5: "spring", 6: "summer", 7: "summer", 8: "summer"}.get(d.month, "autumn")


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


def _write_calibration_svg(path, model_metrics, metric="threshold_calibration",
                           title="Threshold probability calibration"):
    """Write a dependency-free threshold reliability plot with bin counts."""
    width, height, panel = 1120, 350, 360
    colors = {"gaussian": "#2b6cb0", "pooled_kde": "#dd6b20", "conditional_kde": "#2f855a"}
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             f'<text x="560" y="24" text-anchor="middle" font-family="sans-serif" font-size="17">{html.escape(title)} (labels show sample count)</text>']
    for p, model in enumerate(("gaussian", "pooled_kde", "conditional_kde")):
        x0, y0, w, h = p * panel + 35, 55, 280, 240
        parts.append(f'<text x="{x0+w/2}" y="46" text-anchor="middle" font-family="sans-serif" font-size="14">{html.escape(model)}</text>')
        parts.append(f'<line x1="{x0}" y1="{y0+h}" x2="{x0+w}" y2="{y0+h}" stroke="#333"/>')
        parts.append(f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y0+h}" stroke="#333"/>')
        parts.append(f'<line x1="{x0}" y1="{y0+h}" x2="{x0+w}" y2="{y0}" stroke="#aaa" stroke-dasharray="5 4"/>')
        parts.append(f'<text x="{x0+w/2}" y="{y0+h+35}" text-anchor="middle" font-family="sans-serif" font-size="12">Forecast probability</text>')
        for tick, label in ((0, "0"), (.5, ".5"), (1, "1")):
            px, py = x0 + tick*w, y0 + h - tick*h
            parts.append(f'<text x="{px}" y="{y0+h+15}" text-anchor="middle" font-family="sans-serif" font-size="10">{label}</text>')
            parts.append(f'<text x="{x0-8}" y="{py+3}" text-anchor="end" font-family="sans-serif" font-size="10">{label}</text>')
        parts.append(f'<text x="{x0-30}" y="{y0+h/2}" text-anchor="middle" transform="rotate(-90 {x0-30} {y0+h/2})" font-family="sans-serif" font-size="12">Observed frequency</text>')
        bins = model_metrics.get(model, {}).get(metric, [])
        for b in bins:
            if b.get("mean_probability") is None or b.get("observed_rate") is None or not b.get("count"):
                continue
            px = x0 + b["mean_probability"] * w
            py = y0 + h - b["observed_rate"] * h
            parts.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="4" fill="{colors[model]}"/>')
            parts.append(f'<text x="{px+5:.2f}" y="{py-5:.2f}" font-family="sans-serif" font-size="8" fill="{colors[model]}">{int(b["count"])}</text>')
    parts.append('</svg>')
    path.write_text("\n".join(parts), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weather_jsonl")
    parser.add_argument("--output-dir", default="reports/evaluation")
    parser.add_argument("--holdout-start", default="2025-11-01")
    parser.add_argument("--holdout-end", default="2026-10-31")
    parser.add_argument("--threshold-min", type=int, default=-50)
    parser.add_argument("--threshold-max", type=int, default=125)
    parser.add_argument("--seed", type=int, default=4710)
    parser.add_argument("--min-train-days", type=int, default=365)
    parser.add_argument("--min-holdout-days", type=int, default=270)
    args = parser.parse_args()
    start, end = _date(args.holdout_start), _date(args.holdout_end)
    grid = np.arange(args.threshold_min, args.threshold_max + 1, dtype=float)
    outdir = Path(args.output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    by_station = defaultdict(list)
    for row in load_weather(args.weather_jsonl):
        by_station[row["station_id"]].append(row)
    predictions, summaries = [], []
    for station in sorted(by_station, key=str):
        rows = by_station[station]
        X = _features(rows)
        dates = np.asarray([r["target_date"].isoformat() for r in rows])
        forecasts = np.asarray([r["forecast_high_f"] for r in rows])
        observed = np.asarray([r["numeric_high_f"] for r in rows])
        residual = observed - forecasts
        labeled = np.isfinite(residual)
        hold_window = np.asarray([start <= r["target_date"] <= end for r in rows])
        cutoffs = [row["cutoff_utc"] for row in rows
                   if row["target_date"] == start and row["cutoff_utc"] is not None]
        if len(cutoffs) != 1:
            summaries.append({"station_id": station, "status": "missing_first_holdout_cutoff"})
            continue
        first_cutoff = cutoffs[0]
        forecast_available = np.asarray([r["availability_utc"] is not None
            and r["cutoff_utc"] is not None and r["availability_utc"] <= r["cutoff_utc"]
            for r in rows])
        hold = hold_window & forecast_available
        pre = np.asarray([r["target_date"] < start and r["availability_utc"] is not None
                          and r["cutoff_utc"] is not None
                          and r["availability_utc"] <= r["cutoff_utc"]
                          and r["outcome_publication_utc"] is not None
                          and r["outcome_publication_utc"] <= first_cutoff for r in rows]) & labeled
        train_idx, eval_idx = np.flatnonzero(pre), np.flatnonzero(hold & labeled)
        train_days = len({rows[i]["target_date"] for i in train_idx})
        holdout_days = len({rows[i]["target_date"] for i in eval_idx})
        if train_days < args.min_train_days or holdout_days < args.min_holdout_days:
            summaries.append({"station_id": station, "status": "ineligible_minimum_coverage",
                "preholdout_numeric_n": int(len(train_idx)), "preholdout_days": train_days,
                "holdout_numeric_n": int(len(eval_idx)), "holdout_days": holdout_days,
                "minimum_train_days": args.min_train_days,
                "minimum_holdout_days": args.min_holdout_days,
                "excluded_holdout_forecasts_unavailable_at_cutoff": int(np.sum(hold_window & ~forecast_available))})
            continue
        if len(train_idx) < 20 or len(eval_idx) == 0:
            summaries.append({"station_id": station, "status": "insufficient_data",
                              "preholdout_numeric_n": int(len(train_idx)),
                              "holdout_numeric_n": int(len(eval_idx))})
            continue
        train_rows = [rows[i] for i in train_idx]
        pub_dates = np.asarray([r["outcome_publication_utc"].strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                                if r["outcome_publication_utc"] else "9999-12-31"
                                for r in train_rows])
        train_cutoffs = np.asarray([r["cutoff_utc"].strftime("%Y-%m-%dT%H:%M:%S.%fZ")
                                    for r in train_rows])
        tuning = tune_bandwidths(
            X[train_idx], residual[train_idx], dates[train_idx], forecasts[train_idx],
            error_bandwidths=(0.75, 1.5, 3.0), predictor_bandwidths=(0.5, 1.0, 2.0),
            lasso_alphas=(0.01, 0.1, 0.5), seasonal_pairs=((1, 2),),
            category_labels=grid, n_splits=4, sigma_floor=0.25,
            label_available_at=pub_dates, fit_cutoff_at=train_cutoffs)
        fit_idx = train_idx
        if len(fit_idx) < 20:
            raise ValueError(f"{station}: fewer than 20 labels available before first holdout cutoff")
        fitted, diagnostics = fit_models(X[fit_idx], residual[fit_idx], X[eval_idx],
                                         tuning["best"], sigma_floor=0.25,
                                         seasonal_pairs=((1, 2),))
        station_predictions = []
        for j, i in enumerate(eval_idx):
            for model, distributions in fitted.items():
                p, rps = _grid_probabilities(distributions[j], forecasts[i], observed[i], grid)
                station_predictions.append({"station_id": str(station),
                    "target_date": dates[i], "model": model,
                    "forecast_high_f": float(forecasts[i]), "observed_high_f": float(observed[i]),
                    "rps": rps, "probabilities": p.tolist(),
                    "effective_neighbors": distributions[j].effective_neighbors,
                    "season": _season(rows[i]["target_date"]),
                    "outcome_source": rows[i].get("outcome_source") or "unspecified"})
        predictions.extend(station_predictions)
        metrics = {}
        for model in ("gaussian", "pooled_kde", "conditional_kde"):
            group = [p for p in station_predictions if p["model"] == model]
            yy = np.asarray([p["observed_high_f"] for p in group])
            forecasts_eval = np.asarray([p["forecast_high_f"] for p in group])
            model_dists = fitted[model]
            interval = {}
            for level in (0.5, 0.8, 0.9):
                alpha = (1 - level) / 2
                lows = np.asarray([_quantile(d, f, alpha) for d, f in zip(model_dists, forecasts_eval)])
                highs = np.asarray([_quantile(d, f, 1 - alpha) for d, f in zip(model_dists, forecasts_eval)])
                interval[str(level)] = {"coverage": float(np.mean((yy >= lows) & (yy <= highs))),
                                        "mean_width_f": float(np.mean(highs - lows))}
            prob_rows, obs_rows = [], []
            for record in group:
                prob_rows.extend(np.cumsum(record["probabilities"])[1:-1].tolist())
                obs_rows.extend((record["observed_high_f"] <= grid).astype(float).tolist())
            seasonal = {}
            for season in ("winter", "spring", "summer", "autumn"):
                sg = [p["rps"] for p in group if p["season"] == season]
                if sg:
                    seasonal[season] = {"n": len(sg), "mean_rps": float(np.mean(sg))}
            source_scores = {}
            for source in sorted({p["outcome_source"] for p in group}):
                src = [p["rps"] for p in group if p["outcome_source"] == source]
                source_scores[source] = {"n": len(src), "mean_rps": float(np.mean(src))}
            metrics[model] = {"n": len(group), "mean_rps": float(np.mean([p["rps"] for p in group])),
                              "seasonal_rps": seasonal, "source_rps": source_scores, "intervals": interval,
                              "threshold_calibration": calibration_bins(prob_rows, obs_rows)}
        by_date = {model: {p["target_date"]: p["rps"] for p in station_predictions if p["model"] == model}
                   for model in ("gaussian", "pooled_kde", "conditional_kde")}
        day_list = sorted(by_date["gaussian"])
        paired = {}
        for a, b in (("pooled_kde", "gaussian"), ("conditional_kde", "gaussian"),
                     ("conditional_kde", "pooled_kde")):
            paired[f"{a}_minus_{b}"] = date_block_bootstrap(
                day_list, [by_date[a][d] for d in day_list], [by_date[b][d] for d in day_list],
                block_length=7, n_boot=2000, seed=args.seed)
        summaries.append({"station_id": str(station), "status": "scored",
            "preholdout_numeric_n": int(len(train_idx)), "final_fit_n": int(len(fit_idx)),
            "holdout_numeric_n": int(len(eval_idx)), "holdout_start": day_list[0],
            "holdout_end": day_list[-1], "first_holdout_cutoff_utc": first_cutoff.isoformat(),
            "preholdout_days": train_days, "holdout_days": holdout_days,
            "training_outcome_sources": sorted({str(r.get("outcome_source") or "unspecified") for r in train_rows}),
            "minimum_coverage": {"train_days": args.min_train_days,
                                 "holdout_days": args.min_holdout_days},
            "excluded_holdout_forecasts_unavailable_at_cutoff": int(np.sum(hold_window & ~forecast_available)),
            "settings": tuning["best"],
            "tuning_fold_scores": tuning["fold_scores"], "models": metrics,
            "selected_feature_indices": diagnostics["selected_feature_indices"],
            "mean_effective_neighbors": float(np.mean(diagnostics["effective_neighbors"])),
            "paired_bootstrap": paired,
            "label_availability_filter": "outcome publication <= first holdout cutoff"})
        _write_calibration_svg(outdir / f"{station}_threshold_calibration.svg", metrics)
    summary = {"threshold_grid_f": grid.tolist(), "holdout": [args.holdout_start, args.holdout_end],
               "seed": args.seed, "block_length_days": 7, "stations": summaries}
    (outdir / "summary.json").write_text(json.dumps(_json_safe(summary), indent=2, allow_nan=False))
    with (outdir / "predictions.jsonl").open("w", encoding="utf-8") as stream:
        for record in predictions:
            stream.write(json.dumps(record, allow_nan=False) + "\n")
    print(f"Wrote {len(predictions)} prediction rows to {outdir}")


if __name__ == "__main__":
    main()
