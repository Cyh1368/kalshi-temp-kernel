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


def contract_row(station, contract, normalized_events):
    sources = defaultdict(list)
    for event in normalized_events:
        if event.get("source"):
            sources[event["source"]].append(event["target_date"])
    benchmark = contract.get("market_benchmark", {})
    settled_leads = [event["cutoff_to_settlement_hours"] for event in normalized_events
                     if event.get("cutoff_to_settlement_hours") is not None]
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--boston", required=True, type=Path)
    parser.add_argument("--expansion", required=True, type=Path)
    parser.add_argument("--weather-source", type=Path, default=Path("data/weather/stations"))
    parser.add_argument("--international", type=Path, default=Path("data/weather/international/coverage.json"))
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    weather, contract, monthly = [], [], []
    for station in sorted(DOMESTIC_SERIES):
        folder = args.boston if station == "KBOS" else args.expansion / station
        coverage = args.weather_source / station / "coverage.json"
        archive = json.loads(coverage.read_text()) if coverage.is_file() else {}
        weather.append(weather_row(station, summary(folder, "weather"), archive,
                                   summary(folder, "governing_weather")))
        contract.append(contract_row(station, summary(folder, "contracts"), list(events(folder))))
        months = folder / "month-coverage.csv"
        if months.is_file():
            with months.open() as stream:
                monthly.extend({"station": station, **row} for row in csv.DictReader(stream))
    write_csv(args.output / "station-weather-scores.csv", weather)
    write_csv(args.output / "station-contract-and-market-scores.csv", contract)
    write_csv(args.output / "station-month-coverage.csv", monthly)
    international = json.loads(args.international.read_text())
    write_csv(args.output / "international-coverage.csv", [
        {"station": station, "city": city, "timezone": zone, "series": "KXHIGHT" + station,
         "frozen_forecast_rows": international[station].get("frozen_cycle_rows"),
         "status": ("frozen_forecast_not_archived" if international[station].get("frozen_cycle_rows") == 0
                    else international[station]["status"])}
        for station, (city, zone) in sorted(INTERNATIONAL_STATIONS.items())
    ])


if __name__ == "__main__":
    main()
