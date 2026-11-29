"""Audit frozen IEM GFS MOS coverage for every international station."""

import argparse
import csv
import hashlib
import io
import json
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError

from design import END, START
from stations import INTERNATIONAL_STATIONS
from weather import fetch_mos


def audit(station, folder):
    start = date.fromisoformat(START) - timedelta(days=1)
    close = date.fromisoformat(END)
    lo = datetime.combine(start, datetime.min.time(), timezone.utc)
    hi = datetime.combine(close, datetime.max.time(), timezone.utc)
    raw, url = fetch_mos(station, "GFS", lo, hi)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not {"station", "runtime", "n_x"}.issubset(reader.fieldnames or []):
        raise ValueError("Unrecognized archive response")
    hours = Counter()
    for row in reader:
        if row["station"] == station and row.get("n_x"):
            hours[row["runtime"][11:13]] += 1
    path = folder / f"{station}.csv"
    path.write_bytes(raw)
    return {
        "station": station, "status": "queried", "product": "GFS",
        "bounds_utc": [lo.isoformat(), hi.isoformat()],
        "n_x_rows_by_cycle": dict(sorted(hours.items())),
        "frozen_cycle_rows": hours["12"],
        "query": url, "source_file": path.name,
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/weather/international"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    summary_path = args.output / "coverage.json"
    existing = json.loads(summary_path.read_text()) if summary_path.exists() else {}
    for station in sorted(INTERNATIONAL_STATIONS):
        if existing.get(station, {}).get("status") == "queried":
            continue
        for attempt in range(4):
            try:
                existing[station] = audit(station, args.output)
                break
            except (URLError, TimeoutError, ValueError) as error:
                existing[station] = {"station": station, "status": "unavailable",
                                     "reason": str(error)}
                if isinstance(error, HTTPError) and error.code in (400, 404, 422):
                    break
                if attempt < 3:
                    time.sleep(2 ** attempt)
        summary_path.write_text(json.dumps(existing, indent=2) + "\n")
        print(json.dumps(existing[station]), flush=True)
        time.sleep(0.3)


if __name__ == "__main__":
    main()
