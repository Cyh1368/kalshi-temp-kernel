#!/usr/bin/env python3
"""Acquire and assemble fixed-cycle IEM MOS weather data for the station inventory.

Usage: python3 scripts/batch_weather.py --stations KLAX KPHX
       python3 scripts/batch_weather.py --all
"""
from __future__ import annotations
import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
import weather
import features
from stations import DOMESTIC_SERIES

START = dt.date(2022, 1, 1)
END = dt.date(2026, 10, 31)
LABEL_ARCHIVE_END_UTC = "2026-11-02T00:00Z"
OUT = ROOT / "data/weather/stations"
AFOS = "https://mesonet.agron.iastate.edu/cgi-bin/afos/retrieve.py"


# CLI uses a standard-time reporting day. The MOS N/X column is a
# daytime 07–19 standard-time maximum with a nominal UTC display time.
def station_config(station: str, timezone: str) -> dict:
    tz = ZoneInfo(timezone)
    std = dt.datetime(2020, 1, 15, 12, tzinfo=tz).utcoffset() or dt.timedelta(0)
    return {
        "station_id": station,
        "forecast_station_id": station,
        "settlement_station_id": None,
        "outcome_station_id": None,
        "timezone": timezone,
        "utc_offset_standard_hours": std.total_seconds() / 3600,
        "reporting_window_local": [0, 24],
        "forecast_window_match": "contained_daytime_proxy",
        "forecast_proxy_window_local_standard": [7, 19],
        "forecast_proxy_target_date_mapping": "nominal 00 UTC next-day MOS N/X column maps to target date using fixed local standard-time date; 00 UTC is not treated as local end time",
        "cutoff_local_hour": 16,
        "cycle_utc": 12,
        "availability_lag_hours": 5,
        "forecast_issue_date_offset_days": -1,
        "require_completed_outcome": True,
        "outcome_source": "NWS CLI (not acquired by this command)",
        "product": "GFS",
        "series": list(DOMESTIC_SERIES[station]),
    }


def write_jsonl(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(x, sort_keys=True) + "\n" for x in rows), encoding="utf-8"
    )


def station_timezone(station):
    # Station timezones are defined explicitly here from standard US airport zones.
    zones = {
        "KBOS": "America/New_York",
        "KEWR": "America/New_York",
        "KPHL": "America/New_York",
        "KDCA": "America/New_York",
        "KTTN": "America/New_York",
        "KATL": "America/New_York",
        "KMIA": "America/New_York",
        "KSDF": "America/New_York",
        "KMSY": "America/Chicago",
        "KHOU": "America/Chicago",
        "KAUS": "America/Chicago",
        "KMDW": "America/Chicago",
        "KMSP": "America/Chicago",
        "KDFW": "America/Chicago",
        "KOKC": "America/Chicago",
        "KSAT": "America/Chicago",
        "KDEN": "America/Denver",
        "KPHX": "America/Phoenix",
        "KLAX": "America/Los_Angeles",
        "KSAN": "America/Los_Angeles",
        "KSFO": "America/Los_Angeles",
        "KSEA": "America/Los_Angeles",
        "KLAS": "America/Los_Angeles",
        "KNYC": "America/New_York",
    }
    return zones[station]


def fetch_cli(station, timezone):
    cli_id = "CLI" + station[1:]
    pieces = []
    query = urllib.parse.urlencode(
        {
            "sdate": f"{START}T00:00Z",
            "edate": LABEL_ARCHIVE_END_UTC,
            "pil": cli_id,
            "fmt": "zip",
            "limit": 9999,
        }
    )
    req = urllib.request.Request(
        AFOS + "?" + query, headers={"User-Agent": weather.USER_AGENT}
    )
    body = None
    for attempt in range(7):
        try:
            body = urllib.request.urlopen(req, timeout=180).read()
            break
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 6:
                raise
            time.sleep(min(90, 8 * (2**attempt)) + random.random() * 2)
    if body is None:
        raise RuntimeError(f"no AFOS response for {station}")
    path = OUT / station / f"{cli_id.lower()}_2022-2026.zip"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    if body.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            pieces.extend((z.read(n), n) for n in z.namelist() if n.endswith(".txt"))
    merged = path
    versions = []
    for body, name in pieces:
        stamp = name.rsplit("_", 1)[-1].removesuffix(".txt")
        pub = dt.datetime.strptime(stamp, "%Y%m%d%H%M").replace(tzinfo=dt.timezone.utc)
        text = body.decode("utf-8", errors="replace")
        heading = re.search(
            r"\.\.\.THE\s+.+?CLIMATE SUMMARY FOR\s+([A-Z]+)\s+(\d{1,2})\s+(\d{4})\.\.\.",
            text,
            re.I,
        )
        if not heading:
            continue
        try:
            target = dt.datetime.strptime(
                "%s %s %s" % heading.groups(), "%B %d %Y"
            ).date()
        except ValueError:
            continue
        if not START <= target <= END:
            continue
        try:
            row = weather.parse_nws_cli(
                text,
                target.isoformat(),
                pub.isoformat().replace("+00:00", "Z"),
                stamp,
                f"iem-afos-zip:{name}",
                station_id=cli_id,
                timezone=timezone,
            )
        except ValueError as e:
            row = {
                "station_id": cli_id,
                "target_date": target.isoformat(),
                "value": None,
                "units": "F",
                "source": "NWS CLI",
                "publication_utc": pub.isoformat().replace("+00:00", "Z"),
                "revision_id": stamp,
                "source_uri": f"iem-afos-zip:{name}",
                "exclusion_reason": str(e),
            }
        versions.append(row)
    versions.sort(key=lambda r: (r["target_date"], r.get("publication_utc") or ""))
    completed = {}
    for row in versions:
        if row.get("value") is not None and row.get("completed_day"):
            if row["target_date"] not in completed or row.get(
                "publication_utc", ""
            ) > completed[row["target_date"]].get("publication_utc", ""):
                completed[row["target_date"]] = row
    return versions, [completed[d] for d in sorted(completed)], merged


def run(station, force=False, labels=False):
    timezone = station_timezone(station)
    folder = OUT / station
    rawpath = folder / f"{station.lower()}_gfs_mos_{START}_to_{END}.csv"
    if not rawpath.exists() or force:
        start = dt.datetime.combine(
            START - dt.timedelta(days=1), dt.time(12), dt.timezone.utc
        )
        end = dt.datetime.combine(END, dt.time(12), dt.timezone.utc)
        raw, url = weather.fetch_mos(station, "GFS", start, end)
        rawpath.parent.mkdir(parents=True, exist_ok=True)
        rawpath.write_bytes(raw)
        raw_row_count = max(0, raw.count(b"\n") - 1)
        manifest = {
            "station": station,
            "model": "GFS",
            "cycle_utc": 12,
            "start_utc": start.isoformat(),
            "end_utc": end.isoformat(),
            "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "url": url,
            "raw_sha256": hashlib.sha256(raw).hexdigest(),
            "raw_rows": raw_row_count,
            "availability_lag_hours": 5,
        }
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    raw, raw_row_count, proxies = weather.normalize_mos_csv(
        str(rawpath), station, "GFS", timezone, 5, 12
    )
    # The helper retains original provider valid timestamps and adds the nominal
    # 07-19 local-standard proxy window used by the station-day assembly.
    forecasts = []
    for proxy in proxies:
        if not START <= dt.date.fromisoformat(proxy["target_date"]) <= END:
            continue
        forecasts.append({**proxy, "window_matches_daily_reporting_interval": False})
    write_jsonl(folder / "forecasts_12z.jsonl", forecasts)
    config = station_config(station, timezone)
    if labels:
        versions, outcomes, zip_path = fetch_cli(station, timezone)
        label_manifest = {
            "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "source": "IEM AFOS raw NWS CLI archive",
            "request_url": AFOS
            + "?"
            + urllib.parse.urlencode(
                {
                    "sdate": f"{START}T00:00Z",
                    "edate": LABEL_ARCHIVE_END_UTC,
                    "pil": "CLI" + station[1:],
                    "fmt": "zip",
                    "limit": 9999,
                }
            ),
            "station_id": "CLI" + station[1:],
            "archive_file": str(zip_path.relative_to(ROOT)),
            "archive_bytes": zip_path.stat().st_size,
            "archive_sha256": hashlib.sha256(zip_path.read_bytes()).hexdigest(),
            "version_rows": len(versions),
            "completed_numeric_dates": len(outcomes),
            "selection": "latest published completed numeric YESTERDAY CLI version per target date",
        }
        (folder / "cli_manifest.json").write_text(
            json.dumps(label_manifest, indent=2) + "\n"
        )
        write_jsonl(folder / "cli_versions.jsonl", versions)
        write_jsonl(folder / "cli_completed.jsonl", outcomes)
        config["settlement_station_id"] = "CLI" + station[1:]
        config["outcome_station_id"] = "CLI" + station[1:]
        config["outcome_source"] = "NWS CLI"
        config["label_archive"] = str(zip_path.relative_to(ROOT))
    (folder / "config.json").write_text(json.dumps(config, indent=2) + "\n")
    dates = [START + dt.timedelta(days=i) for i in range((END - START).days + 1)]
    # No labels are fabricated; later outcome join can reuse this canonical file.
    canonical = weather.assemble_station_days(
        config, forecasts, outcomes if labels else [], dates
    )
    write_jsonl(folder / "station_days.jsonl", canonical)
    with rawpath.open(encoding="utf-8-sig") as source:
        augmented = list(features.augment(canonical, csv.DictReader(source)))
    write_jsonl(folder / "station_days_features.jsonl", augmented)
    eligible = sum(x["forecast_high_f"] is not None for x in canonical)
    report = {
        "station": station,
        "series": config["series"],
        "timezone": timezone,
        "target_dates": len(dates),
        "raw_mos_rows": raw_row_count,
        "fixed_12z_forecast_rows": len(forecasts),
        "eligible_forecast_dates": eligible,
        "eligible_with_numeric_outcome": sum(
            x["forecast_high_f"] is not None and x["numeric_high_f"] is not None
            for x in canonical
        ),
        "completed_numeric_outcome_dates": len(outcomes) if labels else 0,
        "outcomes_status": "NWS CLI acquired" if labels else "not acquired",
        "forecast_date_min": min((x["target_date"] for x in forecasts), default=None),
        "forecast_date_max": max((x["target_date"] for x in forecasts), default=None),
        "raw_file": str(rawpath.relative_to(ROOT)),
        "canonical_file": str((folder / "station_days.jsonl").relative_to(ROOT)),
        "features_file": str(
            (folder / "station_days_features.jsonl").relative_to(ROOT)
        ),
        "feature_eligible": {
            key: sum(x.get(key) is not None for x in augmented)
            for key in ("cloud_cover", "dew_point_f", "precip_probability")
        },
    }
    (folder / "coverage.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


def assemble_cached(station):
    """Reassemble canonical days from cached forecasts and selected CLI labels."""
    folder = OUT / station
    config = json.loads((folder / "config.json").read_text())

    def lines(path):
        return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]

    forecasts = lines(folder / "forecasts_12z.jsonl")
    outcomes = lines(folder / "cli_completed.jsonl")
    dates = [START + dt.timedelta(days=i) for i in range((END - START).days + 1)]
    canonical = weather.assemble_station_days(config, forecasts, outcomes, dates)
    write_jsonl(folder / "station_days.jsonl", canonical)
    rawpath = folder / f"{station.lower()}_gfs_mos_{START}_to_{END}.csv"
    with rawpath.open(encoding="utf-8-sig") as source:
        augmented = list(features.augment(canonical, csv.DictReader(source)))
    write_jsonl(folder / "station_days_features.jsonl", augmented)
    expected = 24 * 60 * 60
    bad_duration = []
    late_or_incomplete = []
    for row in canonical:
        a = weather._utc(row["reporting_window_start_utc"])
        b = weather._utc(row["reporting_window_end_utc"])
        if (b - a).total_seconds() != expected:
            bad_duration.append(row["target_date"])
        if row.get("numeric_high_f") is not None:
            pub = weather._utc(row.get("outcome_publication_utc"))
            if not pub or pub < b:
                late_or_incomplete.append(row["target_date"])
    report = json.loads((folder / "coverage.json").read_text())
    report.update(
        {
            "eligible_forecast_dates": sum(
                r.get("forecast_high_f") is not None for r in canonical
            ),
            "eligible_with_numeric_outcome": sum(
                r.get("forecast_high_f") is not None
                and r.get("numeric_high_f") is not None
                for r in canonical
            ),
            "reporting_window_hours": 24,
            "invalid_reporting_duration_dates": bad_duration,
            "outcome_publication_before_window_end_dates": late_or_incomplete,
            "features_file": str(
                (folder / "station_days_features.jsonl").relative_to(ROOT)
            ),
            "feature_eligible": {
                k: sum(r.get(k) is not None for r in augmented)
                for k in ("cloud_cover", "dew_point_f", "precip_probability")
            },
        }
    )
    (folder / "coverage.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--stations", nargs="*", default=[])
    p.add_argument("--all", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--labels", action="store_true")
    p.add_argument(
        "--assemble-cached",
        "--offline",
        dest="assemble_cached",
        action="store_true",
        help="rebuild canonical and feature datasets from cached MOS/CLI inputs only; fails when required cache files are absent",
    )
    a = p.parse_args()
    stations = sorted(DOMESTIC_SERIES) if a.all else a.stations
    if not stations:
        p.error("supply --stations IDs or --all")
    for s in stations:
        if a.assemble_cached:
            print(json.dumps(assemble_cached(s.upper())))
        else:
            run(s.upper(), a.force, a.labels)


if __name__ == "__main__":
    main()
