"""Write review tables from the frozen station runs and inventory."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import median

from stations import DOMESTIC_SERIES, INTERNATIONAL_STATIONS

MODELS = ("gaussian", "pooled_kde", "conditional_kde")


def summary(folder, cohort):
    path = folder / cohort / "summary.json"
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text())["stations"]
    return rows[0] if rows else {}


def events(folder):
    path = folder / "events.jsonl"
    if not path.is_file():
        return
    with path.open() as stream:
        yield from (json.loads(row) for row in stream)


def write_csv(path, rows):
    if not rows:
        return
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def weather_row(station, weather, archive, governing):
    return {
        "station": station, "series": "|".join(DOMESTIC_SERIES[station]),
        "expected_dates": archive.get("target_dates"),
        "valid_forecasts": archive.get("eligible_forecast_dates"),
        "completed_nws_labels": archive.get("completed_numeric_outcome_dates"),
        "train_days": weather.get("final_fit_n", weather.get("preholdout_days")),
        "holdout_days": weather.get("holdout_days"),
        "first_holdout_date": weather.get("holdout_start"),
        "last_holdout_date": weather.get("holdout_end"),
        **{f"{m}_rps": weather.get("models", {}).get(m, {}).get("mean_rps") for m in MODELS},
        "nws_evaluation_status": weather.get("status", "no_matching_forecast_or_labels"),
        "governing_train_days": governing.get("final_fit_n", governing.get("preholdout_days")),
        "governing_holdout_days": governing.get("holdout_days"),
        "governing_evaluation_status": governing.get("status", "not_eligible"),
    }


def scored_event_keys(folder):
    """Event tickers actually scored in the holdout, used to scope horizon statistics."""
    path = folder / "contracts" / "predictions.jsonl"
    if not path.is_file():
        return set()
    with path.open() as stream:
        return {json.loads(row)["event_ticker"] for row in stream if row.strip()}


def contract_row(station, contract, normalized_events, scored=()):
    sources = defaultdict(list)
    for event in normalized_events:
        if event.get("source"):
            sources[event["source"]].append(event["target_date"])
    benchmark = contract.get("market_benchmark", {})
    settled_leads = [event["cutoff_to_settlement_hours"] for event in normalized_events
                     if event.get("cutoff_to_settlement_hours") is not None]
    scored_leads = [event["cutoff_to_settlement_hours"] for event in normalized_events
                    if event.get("cutoff_to_settlement_hours") is not None
                    and event["event_ticker"] in scored]
    return {
        "station": station,
        "event_metadata_count": len(normalized_events),
        "holdout_event_count": contract.get("event_count_in_holdout"),
        "paired_contract_days": contract.get("eligible_contract_events", 0),
        "contract_coverage_met": contract.get("meets_contract_coverage", False),
        "market_coverage_met": contract.get("meets_market_coverage", False),
        "quote_paired_days": contract.get("market_eligible_events", 0),
        "quote_paired_share": benchmark.get("share_of_model_scored_events"),
        "mean_quote_spread_dollars": benchmark.get("mean_yes_spread"),
        "mean_raw_midpoint_sum": benchmark.get("mean_raw_midpoint_sum"),
        "median_cutoff_to_settlement_hours": median(settled_leads) if settled_leads else None,
        "median_cutoff_to_settlement_hours_scored_events":
            median(scored_leads) if scored_leads else None,
        "scored_events_with_lead_time": len(scored_leads),
        **{f"{m}_{score}": contract.get("models", {}).get(m, {}).get(f"mean_{score}")
           for m in MODELS for score in ("log_loss", "brier")},
        **{f"paired_{m}_{score}": benchmark.get("scores", {}).get(m, {}).get(f"mean_{score}")
           for m in (*MODELS, "market") for score in ("log_loss", "brier")},
        "governing_sources_and_dates": "|".join(
            f"{source}: {min(dates)} to {max(dates)} ({len(dates)} events)"
            for source, dates in sorted(sources.items())
        ),
        "evaluation_status": contract.get("status", "no_evaluation"),
    }


def quote_row(contract_row_values, record):
    """Decompose the loss from settled events to paired quote-scored events for one station."""
    sampling = record.get("sampling") or record.get("sampled") or {}
    coverage = record.get("coverage", {})
    settled = contract_row_values["holdout_event_count"]
    candidates = sampling.get("candidate_event_count")
    paired = contract_row_values["quote_paired_days"]
    if contract_row_values["station"] == "KBOS":
        # Boston scored the whole holdout window, so no sample cap applied.
        sampled, method = settled, "full_holdout_window"
    elif candidates is None:
        sampled, method = None, "not_retrieved"
    else:
        sampled = sampling.get("selected_event_count")
        method = ("all_candidates" if sampled == candidates
                  else f"evenly_spaced_max_{sampling.get('sample_max')}")
    return {
        "station": contract_row_values["station"],
        "settled_holdout_events": settled,
        "open_at_cutoff_candidates": candidates,
        "candidate_floor_applied_days": sampling.get("min_candidate_days"),
        "sampled_for_quote_retrieval": sampled,
        "retrieval_attempts": settled if sampled == settled else coverage.get("attempted_events"),
        "candidates_not_sampled": None if candidates is None or sampled is None
        else max(candidates - sampled, 0),
        "sampled_without_complete_quotes": None if sampled is None else max(sampled - paired, 0),
        "paired_scored_quote_events": paired,
        "share_of_model_scored_events": contract_row_values["quote_paired_share"],
        "passes_60_day_floor": contract_row_values["market_coverage_met"],
        "retrieval_status": record.get("status", "no_retrieval_record"),
        "sampling_method": method,
    }


def seasonal_rows(station, weather, contracts):
    for model in MODELS:
        for season, result in weather.get("models", {}).get(model, {}).get("seasonal_rps", {}).items():
            yield {"station": station, "model": model, "season": season, "cohort": "weather",
                   "n": result["n"], "rps": result["mean_rps"], "log_loss": None, "brier": None}
        for season, result in contracts.get("models", {}).get(model, {}).get("seasonal", {}).items():
            yield {"station": station, "model": model, "season": season, "cohort": "contracts",
                   "n": result["n"], "rps": None, "log_loss": result["mean_log_loss"],
                   "brier": result["mean_brier"]}


def interval_rows(station, weather):
    for model in MODELS:
        result = weather.get("models", {}).get(model, {})
        for level, interval in result.get("intervals", {}).items():
            yield {"station": station, "model": model, "nominal_coverage": level, "days": result["n"],
                   "observed_coverage": interval["coverage"], "mean_width_f": interval["mean_width_f"],
                   "mean_effective_neighbors": weather.get("mean_effective_neighbors")
                   if model == "conditional_kde" else None}


def fit_rows(station, weather):
    for model, settings in weather.get("settings", {}).items():
        for fold in weather.get("tuning_fold_scores", []):
            if fold["model"] != model or any(
                fold[name] != settings[name] for name in
                ("error_bandwidth", "predictor_bandwidth", "lasso_alpha")
            ):
                continue
            yield {"station": station, "first_holdout_cutoff_utc":
                   weather["first_holdout_cutoff_utc"], "final_fit_rows": weather["final_fit_n"],
                   "final_conditional_feature_indices":
                   "|".join(map(str, weather["selected_feature_indices"])), **fold}


def comparison_rows(station, weather, contracts):
    for cohort, values in (
        ("weather_rps", weather.get("paired_bootstrap", {})),
        ("contract", contracts.get("paired_bootstrap", {})),
        ("market_paired", contracts.get("market_benchmark", {}).get("paired_bootstrap", {})),
    ):
        for comparison, interval in values.items():
            yield {"station": station, "cohort": cohort, "comparison": comparison,
                   "includes_zero": interval["ci_2_5"] <= 0 <= interval["ci_97_5"], **interval}


def source_rows(station, contracts):
    for source, cohort in contracts.get("source_specific_models", {}).items():
        for model, scores in cohort["models"].items():
            transfer = scores.get("numeric_transfer", {})
            yield {"station": station, "source": source, "model": model, "events": scores["n"],
                   "log_loss": scores.get("mean_log_loss"), "brier": scores.get("mean_brier"),
                   "verified_numeric_labels": transfer.get("n"), "transfer_rps": transfer.get("mean_rps")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boston", required=True, type=Path)
    parser.add_argument("--expansion", required=True, type=Path)
    parser.add_argument("--weather-source", type=Path, default=Path("data/weather/stations"))
    parser.add_argument("--international", type=Path, default=Path("data/weather/international/coverage.json"))
    parser.add_argument("--catalog", type=Path, default=Path("data/market/daily_high_station_inventory.json"))
    parser.add_argument("--quote-log", type=Path, default=Path("data/market/cutoff_quote_acquisition_log.jsonl"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    weather, contract, monthly, seasonal, intervals, fits = [], [], [], [], [], []
    comparisons, sources = [], []
    for station in sorted(DOMESTIC_SERIES):
        folder = args.boston if station == "KBOS" else args.expansion / station
        coverage = args.weather_source / station / "coverage.json"
        archive = json.loads(coverage.read_text()) if coverage.is_file() else {}
        current_weather = summary(folder, "weather")
        current_contract = summary(folder, "contracts")
        weather.append(weather_row(station, current_weather, archive,
                                   summary(folder, "governing_weather")))
        station_events = list(events(folder))
        contract.append(contract_row(station, current_contract, station_events,
                                     scored_event_keys(folder)))
        seasonal.extend(seasonal_rows(station, current_weather, current_contract))
        intervals.extend(interval_rows(station, current_weather))
        fits.extend(fit_rows(station, current_weather))
        comparisons.extend(comparison_rows(station, current_weather, current_contract))
        sources.extend(source_rows(station, current_contract))
        months = folder / "month-coverage.csv"
        if months.is_file():
            with months.open() as stream:
                monthly.extend({"station": station, **row} for row in csv.DictReader(stream))
    write_csv(args.output / "station-weather-scores.csv", weather)
    write_csv(args.output / "station-contract-and-market-scores.csv", contract)
    write_csv(args.output / "station-month-coverage.csv", monthly)
    write_csv(args.output / "station-seasonal-scores.csv", seasonal)
    write_csv(args.output / "station-weather-intervals.csv", intervals)
    write_csv(args.output / "station-validation-splits.csv", fits)
    write_csv(args.output / "station-paired-differences.csv", comparisons)
    write_csv(args.output / "station-contract-source-scores.csv", sources)
    if args.quote_log.is_file():
        samples = {}
        with args.quote_log.open() as stream:
            for line in stream:
                record = json.loads(line)
                station = record["station_id"]
                attempts = record.get("coverage", {}).get("attempted_events", 0)
                if station not in samples or attempts > samples[station].get(
                        "coverage", {}).get("attempted_events", 0):
                    samples[station] = record
        write_csv(args.output / "station-quote-coverage.csv", [
            quote_row(row, samples.get(row["station"], {})) for row in contract
        ])
    international = json.loads(args.international.read_text())
    write_csv(args.output / "international-coverage.csv", [
        {"station": station, "city": city, "timezone": zone, "series": "KXHIGHT" + station,
         "frozen_forecast_rows": international[station].get("frozen_cycle_rows"),
         "status": ("frozen_forecast_not_archived" if international[station].get("frozen_cycle_rows") == 0
                    else international[station]["status"])}
        for station, (city, zone) in sorted(INTERNATIONAL_STATIONS.items())
    ])
    catalog = json.loads(args.catalog.read_text())
    inventory = []
    for group in catalog["domestic_stations"]:
        station = group["station_id"]
        info = args.weather_source / station / "config.json"
        metadata = json.loads(info.read_text()) if info.is_file() else {}
        aliases = group["series_aliases"]
        inventory.append({
            "station": station, "scope": "domestic", "timezone": metadata.get("timezone"),
            "forecast_station": station, "settlement_station": "CLI" + station[1:],
            "series": "|".join(a["series_ticker"] for a in aliases),
            "series_event_coverage": "|".join(
                f'{a["series_ticker"]} {a["first_event_date_in_study_window"] or "—"}'
                f' to {a["last_event_date_in_study_window"] or "—"}'
                f' ({a["event_count_in_study_window"]} events)' for a in aliases
            ),
        })
    for item in catalog["other_series"]:
        station = item.get("international_station_id")
        inventory.append({
            "station": station, "scope": item["scope"], "timezone": item.get("international_timezone"),
            "forecast_station": station, "settlement_station": station,
            "series": item["series_ticker"],
            "series_event_coverage": "Forecast excluded" if station else "No fixed physical station",
        })
    write_csv(args.output / "station-inventory.csv", inventory)


if __name__ == "__main__":
    main()
