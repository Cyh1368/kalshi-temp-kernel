"""Verify paired cohort keys, timestamp ordering, and distribution invariants."""

import argparse
import json
import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from contracts import coherent_partition, utc

MODELS = {"gaussian", "pooled_kde", "conditional_kde"}


def records(path):
    with path.open() as lines:
        return [json.loads(line) for line in lines if line.strip()]


def require(condition, label):
    if not condition:
        raise ValueError(label)


def distribution(values, label):
    require(all(math.isfinite(value) and 0 <= value <= 1 + 1e-10 for value in values), label)
    require(math.isclose(sum(values), 1, abs_tol=1e-10, rel_tol=0), label)


def audit_weather(path):
    seen = {}
    for row in records(path):
        day = date.fromisoformat(row["target_date"])
        key = (row["station_id"], str(day))
        require(key not in seen, f"Duplicate station-day {key}")
        seen[key] = row
        report_start = utc(row["reporting_window_start_utc"])
        report_end = utc(row["reporting_window_end_utc"])
        cutoff = utc(row["cutoff_utc"])
        require(report_end - report_start == timedelta(days=1), f"Invalid climate day {key}")
        if row.get("forecast_high_f") is not None:
            issue, availability = (utc(row[field]) for field in ("issue_utc", "availability_utc"))
            first, last = (utc(row[field]) for field in
                           ("forecast_valid_start_utc", "forecast_valid_end_utc"))
            require(issue.hour == 12 and issue.date() == day - timedelta(days=1), f"Invalid cycle {key}")
            require(issue < availability <= cutoff < first < last, f"Forecast timestamp order {key}")
            require(report_start <= first < last <= report_end, f"Proxy outside climate day {key}")
            require(last - first == timedelta(hours=12), f"Unexpected MOS valid window {key}")
        if row.get("numeric_high_f") is not None:
            publication = utc(row["outcome_publication_utc"])
            require(publication is not None and publication >= report_end, f"CLI not complete {key}")
    return seen


def audit_events(path, weather):
    observed = {}
    tickers = set()
    for row in records(path):
        event = row["event_ticker"]
        location = (row["station_id"], row["target_date"])
        require(event not in observed, f"Duplicate event {event}")
        observed[event] = row
        if row.get("exclusion_reason"):
            continue
        bins = row["bins"]
        require(coherent_partition(bins), f"Invalid partition {event}")
        require(sum(b["result"] == "yes" for b in bins) == 1, f"Ambiguous result {event}")
        cutoff = utc(row["cutoff_utc"])
        require(utc(weather[location]["cutoff_utc"]) == cutoff, f"Weather cutoff mismatch {event}")
        for market in bins:
            ticker = market["market_ticker"]
            require(ticker not in tickers, f"Duplicate market {ticker}")
            tickers.add(ticker)
            if row.get("quote_exclusion_reason") is not None:
                continue
            quote = market["quote"]
            first, last = utc(quote["interval_start_utc"]), utc(quote["interval_end_utc"])
            opening, closing = utc(market["open_utc"]), utc(market["close_utc"])
            require(opening <= first < last <= cutoff < closing, f"Quote timing {ticker}")
            require(cutoff - first <= timedelta(minutes=60), f"Stale quote {ticker}")
            require(0 <= quote["bid"] <= quote["ask"] <= 1, f"Invalid price {ticker}")
        if not row.get("quote_exclusion_reason"):
            distribution([market["quote"]["probability"] for market in bins], event)
    return observed


def audit_weather_scores(path, weather):
    paired = defaultdict(set)
    for row in records(path):
        key = (row["station_id"], row["target_date"])
        label = weather[key]["numeric_high_f"]
        require(label == row["observed_high_f"], f"Prediction outcome mismatch {key}")
        require(row["model"] not in paired[key], f"Duplicate model prediction {key}")
        paired[key].add(row["model"])
        distribution(row["probabilities"], key)
    require(all(models == MODELS for models in paired.values()), "Weather comparators unpaired")
    return len(paired)


def audit_contract_scores(path, observed):
    count = 0
    seen = set()
    for row in records(path):
        event = row["event_ticker"]
        require(event not in seen, f"Duplicate event score {event}")
        seen.add(event)
        actual = observed[event]
        require(actual["winner"] == row["winner"], f"Contract outcome mismatch {event}")
        require(all("probabilities" in row.get(model, {}) for model in MODELS),
                f"Unpaired contract models {event}")
        expected = [b["market_ticker"] for b in actual["bins"]]
        require(row["bin_tickers"] == expected, f"Bin keys mismatch {event}")
        for model in sorted(MODELS | ({"market"} if "market" in row else set())):
            distribution(row[model]["probabilities"], f"{event} {model}")
        count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weather", type=Path)
    parser.add_argument("--events", type=Path)
    parser.add_argument("--weather-predictions", type=Path)
    parser.add_argument("--contract-predictions", type=Path)
    args = parser.parse_args()
    weather = audit_weather(args.weather)
    print(f"{len(weather)} unique station-day keys passed timestamp checks")
    if args.weather_predictions:
        print(f"{audit_weather_scores(args.weather_predictions, weather)} paired weather days")
    if args.events:
        events = audit_events(args.events, weather)
        print(f"{len(events)} unique event keys passed rule and quote checks")
        if args.contract_predictions:
            print(f"{audit_contract_scores(args.contract_predictions, events)} paired contracts")


if __name__ == "__main__":
    main()
