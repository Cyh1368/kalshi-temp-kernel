"""Acquire deterministic, resumable pre-cutoff quote samples by station."""

import argparse
import datetime as dt
import json
from pathlib import Path

from market import OUT, download_cutoff_quotes
from stations import DOMESTIC_SERIES
from batch_weather import station_timezone


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--first-date", type=dt.date.fromisoformat, default=dt.date(2025, 11, 1)
    )
    parser.add_argument(
        "--last-date", type=dt.date.fromisoformat, default=dt.date(2026, 10, 31)
    )
    parser.add_argument("--sample-max", type=int, default=96)
    parser.add_argument("--min-candidate-days", type=int, default=60)
    parser.add_argument(
        "--stations",
        nargs="*",
        choices=sorted(DOMESTIC_SERIES),
        help="station IDs; defaults to the full domestic inventory",
    )
    parser.add_argument(
        "--log", type=Path, default=OUT / "cutoff_quote_acquisition_log.jsonl"
    )
    args = parser.parse_args()
    if args.first_date > args.last_date:
        parser.error("first-date must be on or before last-date")

    selected = args.stations or sorted(DOMESTIC_SERIES)
    args.log.parent.mkdir(parents=True, exist_ok=True)
    for station in selected:
        ticker = DOMESTIC_SERIES[station][0]
        timezone_name = station_timezone(station)
        try:
            row_count = download_cutoff_quotes(
                ticker,
                args.first_date,
                args.last_date,
                local_hour=16,
                freshness_seconds=3600,
                interval=60,
                timezone_name=timezone_name,
                sample_max=args.sample_max,
                min_candidate_days=args.min_candidate_days,
            )
            manifest_path = (
                OUT
                / ticker.lower()
                / (f"quotes_cutoff_{args.first_date}_{args.last_date}_manifest.json")
            )
            manifest = json.loads(manifest_path.read_text())
            record = {
                "station_id": station,
                "series_ticker": ticker,
                "timezone": timezone_name,
                "status": (
                    "completed"
                    if manifest["sampling"]["candidate_threshold_met"]
                    else "below_candidate_threshold"
                ),
                "sampling": manifest["sampling"],
                "coverage": manifest["coverage"],
                "quote_rows": row_count,
                "manifest": str(manifest_path),
            }
        except Exception as exc:
            record = {
                "station_id": station,
                "series_ticker": ticker,
                "timezone": timezone_name,
                "status": "error",
                "error": str(exc),
            }
        with args.log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")
        print(json.dumps(record, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
