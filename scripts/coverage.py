#!/usr/bin/env python3
"""Summarize Boston weather and settled event coverage by calendar month."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path


def read_jsonl(path: Path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def month_key(value: str) -> str:
    return value[:7]


def event_eligible(event: dict) -> bool:
    return event.get("exclusion_reason") is None and bool(event.get("winner"))


def quote_complete(event: dict) -> bool:
    bins = event.get("bins", [])
    return (bool(bins) and event.get("quote_exclusion_reason") is None
            and event.get("eligible_quote_bins") == len(bins))


def summarize(weather_path: Path, events_path: Path, start: date, end: date,
              governing_path: Path | None = None):
    rows = [r for r in read_jsonl(weather_path)
            if start.isoformat() <= r["target_date"] <= end.isoformat()]
    weather_by_month = defaultdict(list)
    for row in rows:
        weather_by_month[month_key(row["target_date"])].append(row)
    event_rows = [r for r in read_jsonl(events_path)
                  if start.isoformat() <= r["target_date"] <= end.isoformat()]
    events_by_month = defaultdict(list)
    for row in event_rows:
        events_by_month[month_key(row["target_date"])].append(row)
    governing_by_month = defaultdict(list)
    if governing_path:
        for row in read_jsonl(governing_path):
            if start.isoformat() <= row["target_date"] <= end.isoformat():
                governing_by_month[month_key(row["target_date"])].append(row)

    counts = Counter()
    day = start
    while day <= end:
        counts[month_key(day.isoformat())] += 1
        day += timedelta(days=1)
    months = sorted(counts)
    results = []
    for month in months:
        w = weather_by_month[month]
        e = events_by_month[month]
        valid = [r for r in w if r.get("forecast_high_f") is not None]
        labels = [r for r in w if r.get("numeric_high_f") is not None]
        sources = Counter(str(r.get("outcome_source") or "missing") for r in labels)
        governing_labels = [r for r in governing_by_month[month]
                            if r.get("numeric_high_f") is not None and not r.get("exclusion_reason")]
        governing_sources = Counter(str(r.get("outcome_source") or "missing") for r in governing_labels)
        weather_exclusions = Counter(str(r.get("exclusion_reason")) for r in w
                                     if r.get("exclusion_reason"))
        eligible = [r for r in e if event_eligible(r)]
        quoted = [r for r in eligible if quote_complete(r)]
        byreason = Counter(str(r.get("exclusion_reason") or "") for r in e)
        quote_reasons = Counter(str(r.get("quote_exclusion_reason") or "") for r in e)
        results.append({
            "month": month, "expected_dates": counts[month],
            "weather_rows": len(w), "valid_forecasts": len(valid),
            "numeric_labels": len(labels),
            "paired_weather_rows": sum(r.get("numeric_high_f") is not None for r in valid),
            "labels_nws": sum(n for s, n in sources.items() if "nws" in s.lower()),
            "labels_twc": sum(n for s, n in sources.items() if "weather company" in s.lower() or "twc" in s.lower()),
            "governing_numeric_labels": len(governing_labels),
            "governing_labels_nws": sum(n for s, n in governing_sources.items() if "nws" in s.lower()),
            "governing_labels_twc": sum(n for s, n in governing_sources.items() if "weather company" in s.lower() or "twc" in s.lower()),
            "weather_exclusions": ";".join(f"{k}:{v}" for k, v in sorted(weather_exclusions.items())),
            "eligible_bin_events": len(eligible), "complete_quote_events": len(quoted),
            "events_seen": len(e),
            "event_exclusions": ";".join(f"{k}:{v}" for k, v in sorted(byreason.items()) if k),
            "quote_exclusions": ";".join(f"{k}:{v}" for k, v in sorted(quote_reasons.items()) if k),
        })
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--weather", type=Path, required=True)
    p.add_argument("--events", type=Path, required=True)
    p.add_argument("--governing", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--start", type=date.fromisoformat, default=date(2022, 1, 1))
    p.add_argument("--end", type=date.fromisoformat, default=date(2026, 10, 31))
    a = p.parse_args()
    fields = ["month", "expected_dates", "weather_rows", "valid_forecasts",
              "numeric_labels", "paired_weather_rows", "labels_nws", "labels_twc", "governing_numeric_labels",
              "governing_labels_nws", "governing_labels_twc", "eligible_bin_events",
              "weather_exclusions", "complete_quote_events", "events_seen",
              "event_exclusions", "quote_exclusions"]
    a.output.parent.mkdir(parents=True, exist_ok=True)
    with a.output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(summarize(a.weather, a.events, a.start, a.end, a.governing))


if __name__ == "__main__":
    main()
