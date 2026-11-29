"""Score the settled contract cohort split by the governing source named in each event rule.

The headline contract cohort pools every station that clears the frozen coverage floor. This
script splits the same cohort by the source each event rule named (NWS climatological report
versus The Weather Company), reports the sample sizes, and reuses the frozen date-block
bootstrap so the differences stay comparable to the pooled result.
"""

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from design import MIN_CONTRACT_DAYS
from pool import calculate, MODELS

NWS = "NWS climatological report"
TWC = "The Weather Company"


def source_class(source):
    if not source:
        return "unrecorded"
    return TWC if "Weather Company" in source else NWS


def load(paths):
    rows, seen = [], set()
    for path in paths:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if row["event_ticker"] in seen:
                raise ValueError(f"Duplicate event {row['event_ticker']}")
            seen.add(row["event_ticker"])
            rows.append(row)
    return rows


def lead_times(paths):
    """Cutoff-to-settlement hours per event, read from each run's events.jsonl."""
    leads = {}
    for path in paths:
        archive = path.parent.parent / "events.jsonl"
        if not archive.is_file():
            continue
        for line in archive.read_text().splitlines():
            row = json.loads(line)
            if row.get("cutoff_to_settlement_hours") is not None:
                leads[row["event_ticker"]] = row["cutoff_to_settlement_hours"]
    return leads


def summarize(values):
    if not values:
        return {}
    ordered = sorted(values)
    return {"events": len(ordered),
            "median_hours": round(statistics.median(ordered), 2),
            "p25_hours": round(ordered[len(ordered) // 4], 2),
            "p75_hours": round(ordered[3 * len(ordered) // 4], 2),
            "min_hours": round(ordered[0], 2), "max_hours": round(ordered[-1], 2),
            "share_beyond_48_hours": round(sum(v > 48 for v in ordered) / len(ordered), 4)}


def scores(rows, metric):
    """Average each model's metric over a station-day's events, as the pooled report does."""
    per_day = defaultdict(lambda: defaultdict(list))
    for row in rows:
        for model in MODELS:
            per_day[(row["station_id"], row["target_date"])][model].append(row[model][metric])
    return {key: {model: sum(values) / len(values) for model, values in day.items()}
            for key, day in per_day.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", nargs="+", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--min-station-days", type=int, default=MIN_CONTRACT_DAYS)
    args = parser.parse_args()
    rows = [row for row in load(args.predictions)
            if all("probabilities" in row.get(model, {}) for model in MODELS)]
    days = defaultdict(set)
    for row in rows:
        days[row["station_id"]].add(row["target_date"])
    eligible = {station for station, dates in days.items() if len(dates) >= args.min_station_days}
    cohort = [row for row in rows if row["station_id"] in eligible]
    leads = lead_times(args.predictions)
    cohort_leads = [leads[row["event_ticker"]] for row in cohort
                    if row["event_ticker"] in leads]
    report = {"min_station_days": args.min_station_days,
              "stations": len(eligible), "events": len(cohort),
              "excluded_stations": sorted(set(days) - eligible),
              "cutoff_to_settlement_hours": summarize(cohort_leads), "sources": {}}
    for name in sorted({source_class(row["source"]) for row in cohort}):
        subset = [row for row in cohort if source_class(row["source"]) == name]
        stations = sorted({row["station_id"] for row in subset})
        entry = {"stations": len(stations), "station_list": stations, "events": len(subset),
                 "station_days": len({(row["station_id"], row["target_date"]) for row in subset}),
                 "cutoff_to_settlement_hours": summarize(
                     [leads[row["event_ticker"]] for row in subset
                      if row["event_ticker"] in leads])}
        for metric in ("log_loss", "brier"):
            result = calculate(scores(subset, metric), models=MODELS, metric=metric)
            entry[metric] = {
                "mean": result["equal_station_weight"][f"mean_{metric}"],
                "conditional_minus_gaussian":
                    result["equal_station_weight"]["paired"]["conditional_kde_minus_gaussian"],
                "conditional_minus_pooled":
                    result["equal_station_weight"]["paired"]["conditional_kde_minus_pooled_kde"],
            }
        report["sources"][name] = entry
    text = json.dumps(report, indent=1, sort_keys=True)
    if args.output:
        args.output.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
