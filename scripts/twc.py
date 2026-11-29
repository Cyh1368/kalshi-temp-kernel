"""Acquire and normalize the public Weather Company climate feed for Kalshi."""

import argparse
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

BASE = "https://weather.com/kalshi/api/climate/primary"
UTC = timezone.utc


def day_range(start, end):
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def url(day):
    return f"{BASE}?date={day}"


def curl_config(start, end, directory):
    directory.mkdir(parents=True, exist_ok=True)
    print("parallel\nparallel-max = 4\nfail-early")
    pending = [day for day in day_range(start, end)
               if not (directory / f"{day}.json").exists()]
    for index, day in enumerate(pending):
        if index:
            print("next")
        print(f'url = "{url(day)}"\noutput = "{directory / f"{day}.download"}"')
        print('fail\nsilent\nshow-error\nretry = 2\nmax-time = 40')


def normalize(start, end, directory):
    manifest = []
    observations = []
    for day in day_range(start, end):
        final = directory / f"{day}.json"
        partial = directory / f"{day}.download"
        source = final if final.exists() else partial
        if not source.exists():
            continue
        raw = source.read_bytes()
        payload = json.loads(raw)
        if payload.get("date") != str(day) or not isinstance(payload.get("results"), list):
            raise ValueError(f"Unexpected settlement feed response for {day}")
        if source == partial:
            partial.rename(final)
        manifest.append({
            "url": url(day),
            "file": final.name,
            "retrieved_utc": datetime.fromtimestamp(
                final.stat().st_mtime, tz=UTC).isoformat(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "official_reports": payload.get("officialReports"),
        })
        for result in payload["results"]:
            station = result.get("station") or {}
            data = result.get("data") or {}
            observations.append({
                "station_id": station.get("icao"),
                "cli_id": station.get("cliId"),
                "target_date": str(day),
                "reported_date": data.get("reportDate"),
                "high_f": data.get("maxTemp"),
                "publication_utc": data.get("issueTime") or None,
                "report_status": result.get("status"),
                "is_official": data.get("isOfficial"),
                "source": "The Weather Company",
                "time_zone": station.get("timezone"),
                "raw_file": final.name,
            })
    for name, values in (("manifest.json", manifest), ("observations.json", observations)):
        (directory / name).write_text(json.dumps(values, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("curl-config", "normalize"))
    parser.add_argument("start", type=date.fromisoformat)
    parser.add_argument("end", type=date.fromisoformat)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.end < args.start:
        parser.error("end must be on or after start")
    operation = curl_config if args.action == "curl-config" else normalize
    operation(args.start, args.end, args.directory)


if __name__ == "__main__":
    main()
