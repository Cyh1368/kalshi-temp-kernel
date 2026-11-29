"""Audit numeric settlement labels against independent station observations."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def rows(path):
    with path.open() as stream:
        for line in stream:
            yield json.loads(line)


def index(items, station_key="station_id"):
    out = {}
    for row in items:
        key = (row[station_key], row["target_date"])
        if key in out:
            raise ValueError(f"Duplicate station date {key}")
        out[key] = row
    return out


def governing_station_days(weather, events, twc):
    for key, row in weather.items():
        out = dict(row)
        out.update(numeric_high_f=None, outcome_source=None, outcome_publication_utc=None,
                   label_available_utc=None, event_ticker=None, outcome_exclusion_reason=None)
        event = events.get(key)
        if not event:
            out["outcome_exclusion_reason"] = "no_matching_daily_event"
        elif event.get("exclusion_reason"):
            out["outcome_exclusion_reason"] = event["exclusion_reason"]
        else:
            out["event_ticker"] = event["event_ticker"]
            out["outcome_source"] = event["source"]
            high = event.get("expiration_high_f")
            if "weather company" in event["source"].lower():
                raw = twc.get(key) or {}
                independent = raw.get("high_f") if raw.get("is_official") else None
                edition = raw.get("report_status")
                published = raw.get("publication_utc")
            else:
                independent = row.get("numeric_high_f")
                edition = row.get("outcome_revision_id")
                published = row.get("outcome_publication_utc")
            out["independent_high_f"] = independent
            out["independent_report_version"] = edition
            if high is None:
                out["outcome_exclusion_reason"] = "missing_common_integer_expiration_value"
            elif independent is None:
                out["outcome_exclusion_reason"] = "missing_independent_source_value"
            elif high != independent:
                out["outcome_exclusion_reason"] = "settlement_source_discrepancy"
            elif not event.get("settlement_utc"):
                out["outcome_exclusion_reason"] = "missing_settlement_time"
            else:
                out["numeric_high_f"] = high
                out["governing_source_publication_utc"] = published or None
                out["label_available_utc"] = event["settlement_utc"]
                out["outcome_publication_utc"] = event["settlement_utc"]
                out["label_availability_basis"] = "exchange settlement time upper bound"
        out["exclusion_reason"] = ("missing_forecast" if out.get("forecast_high_f") is None
                                   else out["outcome_exclusion_reason"])
        yield out


def coverage(station_days, events):
    monthly = defaultdict(Counter)
    for row in station_days:
        key = (row["station_id"], row["target_date"][:7])
        c = monthly[key]
        c["expected_dates"] += 1
        c["valid_forecasts"] += row.get("forecast_high_f") is not None
        c["verified_numeric_labels"] += row.get("numeric_high_f") is not None
        c["paired_forecast_and_numeric"] += row.get("exclusion_reason") is None
        if row.get("exclusion_reason"):
            c[row["exclusion_reason"]] += 1
        event = events.get((row["station_id"], row["target_date"]))
        if event:
            c["events"] += 1
            c["eligible_bins"] += event.get("exclusion_reason") is None
            c["complete_quote_sets"] += event.get("quote_exclusion_reason") is None
    return [{"station_id": s, "month": m, **counts} for (s, m), counts in sorted(monthly.items())]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weather", type=Path)
    parser.add_argument("events", type=Path)
    parser.add_argument("twc", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    weather = index(rows(args.weather))
    groups = defaultdict(list)
    for row in rows(args.events):
        groups[(row["station_id"], row["target_date"])].append(row)
    # Retain ambiguous station-days for investigation, keeping one row per weather target.
    events = {k: items[0] if len(items) == 1 else
              {**items[0], "exclusion_reason": "multiple_events_for_station_day",
               "quote_exclusion_reason": "multiple_events_for_station_day"}
              for k, items in groups.items()}
    twc = index(json.loads(args.twc.read_text()))
    governed = list(governing_station_days(weather, events, twc))
    with args.output.open("w") as output:
        for row in governed:
            output.write(json.dumps(row, allow_nan=False) + "\n")
    args.output.with_suffix(".coverage.json").write_text(json.dumps(coverage(governed, events), indent=2) + "\n")
    print(Counter(row["exclusion_reason"] or "eligible" for row in governed))


if __name__ == "__main__":
    main()
