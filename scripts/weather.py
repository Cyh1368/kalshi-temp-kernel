#!/usr/bin/env python3
"""Reusable IEM MOS and station-day ingestion helpers.

The commands intentionally preserve provider rows and provenance. They do not
infer an outcome source or turn a MOS valid time into a reporting date without
an explicit station-local reporting window.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

IEM_MOS = "https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py"
USER_AGENT = "kalshi-temp-kernel-research/0.1 (reproducible archive retrieval)"


def _urlopen(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read()


def fetch_mos(station: str, model: str, start: dt.datetime, end: dt.datetime) -> tuple[bytes, str]:
    """Fetch inclusive UTC MOS initialization range from the documented IEM CGI."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start/end must include a timezone")
    start, end = start.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc)
    if end < start:
        raise ValueError("end precedes start")
    params = urllib.parse.urlencode({
        "station": station.upper(), "model": model.upper(), "sts": start.strftime("%Y-%m-%dT%H:%MZ"),
        "ets": end.strftime("%Y-%m-%dT%H:%MZ"), "format": "csv",
    })
    url = f"{IEM_MOS}?{params}"
    return _urlopen(url), url


def parse_mos_csv(raw: bytes) -> list[dict[str, str]]:
    """Parse IEM's CSV while tolerating its occasional metadata preamble."""
    text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if "station" in line.lower() and "," in line), None)
    if start is None:
        raise ValueError("IEM response has no CSV header; response may be an error page: " + text[:300])
    return list(csv.DictReader(lines[start:]))


def _field(row: dict, *names: str) -> str | None:
    keys = {str(k).strip().lower(): k for k in row}
    for name in names:
        k = keys.get(name.lower())
        if k is not None and row[k] not in (None, ""):
            return str(row[k]).strip()
    return None


def _utc(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    value = value.strip().replace("Z", "+00:00")
    try:
        out = dt.datetime.fromisoformat(value)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d%H%M"):
            try:
                out = dt.datetime.strptime(value, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    if out.tzinfo is None:
        out = out.replace(tzinfo=dt.timezone.utc)
    return out.astimezone(dt.timezone.utc)


def mos_to_long(rows: list[dict[str, str]], model: str, station: str,
                availability_lag_hours: float = 2.0) -> list[dict]:
    """Canonicalize provider rows, leaving every variable/valid time intact.

    IEM MOS values are raw-encoded provider values. The provider documents n_x
    as max/min temperature in F. Missing/sentinel values are null, never zero.
    """
    out = []
    for row in rows:
        init = _utc(_field(row, "runtime", "init", "timestamp", "date"))
        valid = _utc(_field(row, "ftime", "forecast_time", "valid_time", "fcst_time"))
        available = init + dt.timedelta(hours=availability_lag_hours) if init else None
        for var in ("n_x", "txn", "tmp", "dpt", "cld", "p06", "p12", "p24", "q06", "q12", "q24", "sky"):
            rawval = _field(row, var)
            if rawval is None:
                continue
            try:
                num = float(rawval)
            except ValueError:
                num = math.nan
            missing = not math.isfinite(num) or num <= -900
            out.append({
                "station_id": ( _field(row, "station") or station).upper(), "product": (_field(row, "model") or model).upper(),
                "issue_utc": init.isoformat().replace("+00:00", "Z") if init else None,
                "availability_utc": available.isoformat().replace("+00:00", "Z") if available else None,
                "valid_utc": valid.isoformat().replace("+00:00", "Z") if valid else None,
                "variable": var, "raw_value": rawval, "value": None if missing else num,
                "units": "F" if var in {"n_x", "txn", "tmp", "dpt"} else ("percent" if var.startswith("p") else None),
                "missing": missing, "availability_method": "initialization_plus_lag" if init else "unknown",
                "valid_semantics": "MOS daytime/nighttime period ending approximately at ftime" if var in {"n_x", "txn"} else "instantaneous_or_product_defined",
            })
    return out


def mos_daytime_max_candidates(rows: list[dict[str, str]], model: str, station: str,
                               timezone: str, availability_lag_hours: float = 5.0,
                               cycle_utc: int | None = None) -> list[dict]:
    """Extract the MOS daytime-max proxy (N/X max/min product) by station date.

    NWS MOS describes N/X as daytime maximum / nighttime minimum with periods
    07:00–19:00 and 19:00–08:00 local standard time. In the IEM wide table the
    scalar n_x appears only at the end of these periods. The daytime maximum
    ending at 19 LST is the row whose valid time is 00 UTC on the following
    UTC date. This is a daytime proxy; it is not a full 00:00–24:00 climate
    reporting interval. Full UTC timestamps and proxy interval are retained.
    """
    tz = ZoneInfo(timezone)
    # NWS product windows are explicitly local standard time, so use fixed
    # standard offset (January offset), not daylight-saving civil offset.
    jan = dt.datetime(2020, 1, 15, 12, tzinfo=tz)
    std_offset = jan.utcoffset() or dt.timedelta(0)
    fixed = dt.timezone(std_offset)
    output = []
    for row in rows:
        init = _utc(_field(row, "runtime"))
        valid = _utc(_field(row, "ftime"))
        raw = _field(row, "n_x")
        if init is None or valid is None or not raw:
            continue
        if valid.hour != 0 or valid.minute != 0:
            continue
        if cycle_utc is not None and init.hour != cycle_utc:
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        if not math.isfinite(value) or value <= -900:
            continue
        local_end = valid.astimezone(fixed)
        target_date = local_end.date().isoformat()
        # The product's nominal next-day N/X column is issued at 00 UTC;
        # that UTC stamp is not a station-local end time outside the East Coast.
        # Preserve it as provider_valid_utc and use the documented full 07–19
        # local-standard-time proxy for the target station date.
        target_day = local_end.date()
        target_date = target_day.isoformat()
        local_start = dt.datetime.combine(target_day, dt.time(7), fixed)
        local_proxy_end = dt.datetime.combine(target_day, dt.time(19), fixed)
        proxy_start_utc = local_start.astimezone(dt.timezone.utc)
        proxy_end_utc = local_proxy_end.astimezone(dt.timezone.utc)
        output.append({
            "station_id": (_field(row, "station") or station).upper(),
            "product": (_field(row, "model") or model).upper(),
            "issue_utc": init.isoformat().replace("+00:00", "Z"),
            "availability_utc": (init + dt.timedelta(hours=availability_lag_hours)).isoformat().replace("+00:00", "Z"),
            "target_date": target_date, "variable": "n_x", "value": value, "units": "F",
            "valid_start_utc": proxy_start_utc.isoformat().replace("+00:00", "Z"),
            "valid_end_utc": proxy_end_utc.isoformat().replace("+00:00", "Z"),
            "provider_valid_utc": valid.isoformat().replace("+00:00", "Z"),
            "valid_window_basis": "NWS MOS daytime maximum proxy, 07:00-19:00 local standard time",
            "window_matches_daily_reporting_interval": False,
        })
    return output


def parse_nws_cli(text: str, target_date: str, publication_utc: str | None,
                  revision_id: str | None = None, source_uri: str | None = None,
                  station_id: str = "CLIBOS", timezone: str = "America/New_York") -> dict:
    """Extract the named daily maximum from one NWS CLI text version.

    The caller supplies the CLI product's API publication timestamp and version
    ID, which are not reliably recoverable from the abbreviated WMO header alone.
    Only the exact `TODAY`/`YESTERDAY` block is read; monthly summaries are not
    mistaken for the daily maximum.
    """
    d = dt.date.fromisoformat(target_date)
    month = d.strftime("%B").upper()
    day = str(d.day)
    y = str(d.year)
    # Product date is explicit in the narrative. Daily CLI sometimes reports
    # yesterday's date in an overnight correction; target label remains supplied.
    header = re.search(r"\.\.\.THE\s+.+?CLIMATE SUMMARY FOR\s+([A-Z]+)\s+(\d{1,2})\s+(\d{4})\.\.\.", text, re.I)
    if not header:
        raise ValueError("NWS CLI report date heading not found")
    observed_date = dt.datetime.strptime("%s %s %s" % header.groups(), "%B %d %Y").date()
    if observed_date != d:
        raise ValueError(f"CLI report is for {observed_date}, not requested {d}")
    # Anchor within TEMPERATURE (F), then stop before precipitation section.
    section = re.search(r"TEMPERATURE\s*\(F\)(.*?)(?:PRECIPITATION\s*\(IN\)|$)", text, re.I | re.S)
    if not section:
        raise ValueError("NWS CLI temperature section not found")
    body = section.group(1)
    marker = re.search(r"^\s*TODAY\s*$", body, re.I | re.M)
    block_name = "TODAY"
    if not marker:
        marker = re.search(r"^\s*YESTERDAY\s*$", body, re.I | re.M)
        block_name = "YESTERDAY"
    if marker:
        daily = body[marker.end():]
    else:
        # Some daily CLI revisions omit the section label when only one day is shown.
        daily = body
    match = re.search(r"^\s*MAXIMUM\s+([+-]?\d{1,3})(?:R)?(?=\s|$)", daily, re.I | re.M)
    if not match:
        raise ValueError(f"daily maximum not found in {block_name} section")
    pub = _utc(publication_utc)
    tz = ZoneInfo(timezone)
    standard_offset = dt.datetime(2020, 1, 15, 12, tzinfo=tz).utcoffset() or dt.timedelta(0)
    fixed = dt.timezone(standard_offset)
    day_end = dt.datetime.combine(d + dt.timedelta(days=1), dt.time(), fixed).astimezone(dt.timezone.utc)
    completed = bool(pub and block_name == "YESTERDAY" and pub >= day_end)
    return {"station_id": station_id, "target_date": d.isoformat(), "value": int(match.group(1)),
            "units": "F", "source": "NWS CLI", "publication_utc": publication_utc,
            "revision_id": revision_id, "source_uri": source_uri,
            "observed_report_date": observed_date.isoformat(), "report_block": block_name,
            "completed_day": completed, "preliminary": not completed,
            "fixed_lstd_day_end_utc": day_end.isoformat().replace("+00:00", "Z"),
            "raw_maximum_match": match.group(0).strip()}


def parse_nws_cli_zip(path: str, start_date: str | None = None,
                      end_date: str | None = None, station_id: str = "CLIBOS",
                      timezone: str = "America/New_York") -> list[dict]:
    """Parse all archived CLI versions in an IEM AFOS ZIP, retaining each version."""
    start = dt.date.fromisoformat(start_date) if start_date else None
    end = dt.date.fromisoformat(end_date) if end_date else None
    output = []
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            base = Path(name).name
            stamp = re.search(r"_(\d{12})\.txt$", base)
            if not stamp:
                continue
            try:
                pub = dt.datetime.strptime(stamp.group(1), "%Y%m%d%H%M").replace(tzinfo=dt.timezone.utc)
            except ValueError:
                continue
            body = archive.read(name).decode("utf-8", errors="replace")
            heading = re.search(r"\.\.\.THE\s+.+?CLIMATE SUMMARY FOR\s+([A-Z]+)\s+(\d{1,2})\s+(\d{4})\.\.\.", body, re.I)
            if not heading:
                continue
            try:
                target = dt.datetime.strptime("%s %s %s" % heading.groups(), "%B %d %Y").date()
            except ValueError:
                continue
            if (start and target < start) or (end and target > end):
                continue
            try:
                row = parse_nws_cli(body, target.isoformat(), pub.isoformat().replace("+00:00", "Z"),
                                    base.rsplit("_", 1)[-1].removesuffix(".txt"),
                                    f"iem-afos-zip:{base}")
            except ValueError as exc:
                row = {"station_id": station_id, "target_date": target.isoformat(), "value": None,
                       "units": "F", "source": "NWS CLI", "publication_utc": pub.isoformat().replace("+00:00", "Z"),
                       "revision_id": base.rsplit("_", 1)[-1].removesuffix(".txt"),
                       "source_uri": f"iem-afos-zip:{base}", "exclusion_reason": str(exc)}
            output.append(row)
    output.sort(key=lambda r: (r["target_date"], r.get("publication_utc") or ""))
    return output


def normalize_mos_csv(path: str, station: str, model: str, timezone: str,
                      availability_lag_hours: float = 5.0, cycle_utc: int | None = 12):
    # The archived wide CSV is large enough that materializing every row as a
    # Python dictionary can exceed constrained runner memory. Only the N/X
    # daytime-maximum rows can contribute to this dataset, so filter as we
    # stream while retaining the full source hash and source row count.
    import hashlib
    source = Path(path)
    digest = hashlib.sha256()
    rows = 0
    candidates = []
    with source.open("rb") as stream:
        raw = stream.read()
    digest.update(raw)
    text_lines = raw.decode("utf-8-sig", errors="replace").splitlines()
    header = next((i for i, line in enumerate(text_lines)
                   if "station" in line.lower() and "," in line), None)
    if header is None:
        raise ValueError("IEM response has no CSV header; response may be an error page")
    for row in csv.DictReader(text_lines[header:]):
        rows += 1
        valid = _utc(_field(row, "ftime"))
        init = _utc(_field(row, "runtime"))
        if (valid is not None and init is not None and valid.hour == 0
                and valid.minute == 0 and _field(row, "n_x")
                and (cycle_utc is None or init.hour == cycle_utc)):
            candidates.append(row)
    proxies = mos_daytime_max_candidates(candidates, model, station, timezone,
                                         availability_lag_hours, cycle_utc)
    return raw, rows, proxies


def reporting_window(date: dt.date, tz_name: str, start_hour: int, end_hour: int,
                     basis: str = "standard") -> tuple[dt.datetime, dt.datetime]:
    """Return the rule's station-local interval, defaulting to standard time."""
    civil_tz = ZoneInfo(tz_name)
    civil_noon = dt.datetime.combine(date, dt.time(12), civil_tz)
    if basis == "standard":
        tz = dt.timezone(civil_noon.utcoffset() - (civil_noon.dst() or dt.timedelta(0)))
    elif basis == "civil":
        tz = civil_tz
    else:
        raise ValueError(f"Unknown reporting-time basis: {basis}")
    begin = dt.datetime.combine(date, dt.time(), tz) + dt.timedelta(hours=start_hour)
    end_date = date + dt.timedelta(days=1) if end_hour <= start_hour else date
    end = dt.datetime.combine(end_date, dt.time(), tz) + dt.timedelta(hours=end_hour)
    return begin.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc)


def assemble_station_days(config: dict, forecasts: list[dict], outcomes: list[dict],
                          dates: list[dt.date]) -> list[dict]:
    """Join forecast max-temperature valid windows and exact outcomes by station date.

    Forecasts need `valid_start_utc`, `valid_end_utc`, `value`, `variable`, and
    issue/availability fields. Outcomes need date, value, source, and publication.
    A forecast is selected only when its declared valid window equals the rule
    reporting interval; no nearest-valid-time guess is made.
    """
    tz = config["timezone"]
    window = config["reporting_window_local"]
    begin_hour, end_hour = int(window[0]), int(window[1])
    cutoff_hour = int(config.get("cutoff_local_hour", 16))
    station = config["station_id"]
    forecasts_by_date: dict[str, list[dict]] = {}
    for forecast in forecasts:
        if forecast.get("station_id", station) == station and forecast.get("target_date"):
            forecasts_by_date.setdefault(str(forecast["target_date"]), []).append(forecast)
    outcomes_by_date: dict[str, list[dict]] = {}
    outcome_station = config.get("outcome_station_id", station)
    for outcome in outcomes:
        if outcome.get("station_id", outcome_station) == outcome_station:
            outcomes_by_date.setdefault(str(outcome.get("target_date")), []).append(outcome)
    result = []
    for date in dates:
        start_utc, end_utc = reporting_window(date, tz, begin_hour, end_hour,
                                               config.get("reporting_time_basis", "standard"))
        cutoff = (dt.datetime.combine(date - dt.timedelta(days=1), dt.time(), ZoneInfo(tz))
                  + dt.timedelta(hours=cutoff_hour)).astimezone(dt.timezone.utc)
        candidates = []
        candidates_for_date = forecasts_by_date.get(date.isoformat(), [])
        for f in candidates_for_date:
            if f.get("value") is None:
                continue
            if f.get("variable", "n_x").lower() not in {"n_x", "tx", "tmax", "max_temp", "txn"}:
                continue
            fs, fe = _utc(f.get("valid_start_utc")), _utc(f.get("valid_end_utc"))
            window_match = fs == start_utc and fe == end_utc
            if config.get("forecast_window_match") == "contained_daytime_proxy":
                window_match = fs is not None and fe is not None and start_utc <= fs < fe <= end_utc
                if f.get("target_date") != date.isoformat():
                    window_match = False
            if window_match and _utc(f.get("availability_utc")) and _utc(f["availability_utc"]) <= cutoff:
                candidates.append(f)
        # A cycle is configured explicitly to avoid look-ahead or arbitrary selection.
        cycle = config.get("cycle_utc")
        if cycle:
            candidates = [f for f in candidates if _utc(f.get("issue_utc")) and _utc(f["issue_utc"]).hour == int(cycle)]
        issue_date_offset = config.get("forecast_issue_date_offset_days")
        if issue_date_offset is not None:
            expected_issue_date = date + dt.timedelta(days=int(issue_date_offset))
            candidates = [f for f in candidates if _utc(f.get("issue_utc"))
                          and _utc(f["issue_utc"]).date() == expected_issue_date]
        chosen = sorted(candidates, key=lambda f: f.get("issue_utc") or "")[-1] if candidates else None
        matching = [o for o in outcomes_by_date.get(date.isoformat(), [])
                    if o.get("value") is not None
                    and (not config.get("require_completed_outcome") or o.get("completed_day"))]
        # Preserve outcome versions; choose latest published record and retain selected source metadata.
        matching.sort(key=lambda o: o.get("publication_utc") or "")
        outcome = matching[-1] if matching else None
        result.append({
            "station_id": station, "target_date": date.isoformat(),
            "cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
            "forecast_product": chosen.get("product") if chosen else config.get("product"),
            "forecast_cycle_utc": chosen.get("issue_utc") if chosen else None,
            "issue_utc": chosen.get("issue_utc") if chosen else None,
            "availability_utc": chosen.get("availability_utc") if chosen else None,
            "forecast_valid_start_utc": chosen.get("valid_start_utc") if chosen else None,
            "forecast_valid_end_utc": chosen.get("valid_end_utc") if chosen else None,
            "forecast_valid_window_basis": chosen.get("valid_window_basis") if chosen else None,
            "window_matches_daily_reporting_interval": chosen.get("window_matches_daily_reporting_interval") if chosen else None,
            "reporting_window_start_utc": start_utc.isoformat().replace("+00:00", "Z"),
            "reporting_window_end_utc": end_utc.isoformat().replace("+00:00", "Z"),
            "forecast_high_f": chosen.get("value") if chosen else None,
            "numeric_high_f": outcome.get("value") if outcome else None,
            "outcome_source": outcome.get("source") if outcome else None,
            "outcome_publication_utc": outcome.get("publication_utc") if outcome else None,
            "exclusion_reason": "missing_forecast" if not chosen else ("missing_exact_outcome" if not outcome else None),
        })
    return result


def _load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    fetch = sub.add_parser("fetch-mos", help="retrieve IEM MOS CSV for UTC initialization range")
    fetch.add_argument("--station", required=True); fetch.add_argument("--model", default="GFS")
    fetch.add_argument("--start", required=True, help="ISO timestamp with timezone")
    fetch.add_argument("--end", required=True); fetch.add_argument("--out", required=True)
    fetch.add_argument("--lag-hours", type=float, default=5.0)
    fetch.add_argument("--timezone", default="America/New_York")
    fetch.add_argument("--cycle-utc", type=int, choices=range(24))
    build = sub.add_parser("station-days", help="assemble canonical station-day JSONL")
    build.add_argument("--config", required=True); build.add_argument("--forecasts", required=True)
    build.add_argument("--outcomes", required=True); build.add_argument("--start", required=True)
    build.add_argument("--end", required=True); build.add_argument("--out", required=True)
    normalize = sub.add_parser("normalize-mos-csv", help="normalize an already-downloaded IEM CSV")
    normalize.add_argument("--input", required=True); normalize.add_argument("--station", required=True)
    normalize.add_argument("--model", default="GFS"); normalize.add_argument("--timezone", required=True)
    normalize.add_argument("--lag-hours", type=float, default=5.0); normalize.add_argument("--cycle-utc", type=int, default=12)
    normalize.add_argument("--out", required=True)
    cli = sub.add_parser("parse-cli-zip", help="extract versioned NWS CLI maxima from IEM AFOS ZIP")
    cli.add_argument("--input", required=True); cli.add_argument("--start")
    cli.add_argument("--end"); cli.add_argument("--station-id", default="CLIBOS"); cli.add_argument("--timezone", default="America/New_York"); cli.add_argument("--out", required=True)
    latest_cli = sub.add_parser("select-cli-completed", help="choose latest completed daily CLI version per date")
    latest_cli.add_argument("--input", required=True); latest_cli.add_argument("--out", required=True)
    args = p.parse_args()
    if args.cmd == "fetch-mos":
        start = dt.datetime.fromisoformat(args.start.replace("Z", "+00:00"))
        end = dt.datetime.fromisoformat(args.end.replace("Z", "+00:00"))
        raw, url = fetch_mos(args.station, args.model, start, end)
        Path(args.out).parent.mkdir(parents=True, exist_ok=True); Path(args.out).write_bytes(raw)
        parsed = parse_mos_csv(raw)
        normalized = mos_to_long(parsed, args.model, args.station, args.lag_hours)
        outpath = Path(args.out).with_suffix(".normalized.jsonl")
        with outpath.open("w", encoding="utf-8") as f:
            for row in normalized: f.write(json.dumps(row, sort_keys=True) + "\n")
        proxies = mos_daytime_max_candidates(parsed, args.model, args.station, args.timezone,
                                               args.lag_hours, args.cycle_utc)
        proxy_path = Path(args.out).with_suffix(".daytime_max.jsonl")
        with proxy_path.open("w", encoding="utf-8") as f:
            for row in proxies: f.write(json.dumps(row, sort_keys=True) + "\n")
        manifest = {"retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "url": url,
                    "station": args.station.upper(), "model": args.model.upper(), "raw_sha256": hashlib.sha256(raw).hexdigest(),
                    "rows": len(parsed), "normalized_rows": len(normalized), "daytime_max_proxy_rows": len(proxies),
                    "availability_lag_hours": args.lag_hours, "availability_lag_basis": "conservative configured lag from MOS initialization"}
        Path(args.out + ".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    elif args.cmd == "station-days":
        config = _load_json(args.config)
        def lines(path):
            return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]
        fs, os_ = lines(args.forecasts), lines(args.outcomes)
        a, b = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
        dates = [a + dt.timedelta(days=i) for i in range((b-a).days + 1)]
        rows = assemble_station_days(config, fs, os_, dates)
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            for row in rows: f.write(json.dumps(row, sort_keys=True) + "\n")
    elif args.cmd == "normalize-mos-csv":
        raw, rows, proxies = normalize_mos_csv(args.input, args.station, args.model,
            args.timezone, args.lag_hours, args.cycle_utc)
        out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as f:
            for row in proxies: f.write(json.dumps(row, sort_keys=True) + "\n")
        manifest = {"source_file": args.input, "source_sha256": hashlib.sha256(raw).hexdigest(),
            "station": args.station.upper(), "product": args.model.upper(), "rows": rows,
                    "daytime_max_proxy_rows": len(proxies),
                    "cycle_utc": args.cycle_utc, "availability_lag_hours": args.lag_hours}
        out.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    elif args.cmd == "parse-cli-zip":
        rows = parse_nws_cli_zip(args.input, args.start, args.end, args.station_id, args.timezone)
        out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as f:
            for row in rows: f.write(json.dumps(row, sort_keys=True) + "\n")
        usable = sum(r.get("value") is not None for r in rows)
        manifest = {"source_file": args.input, "source_sha256": hashlib.sha256(Path(args.input).read_bytes()).hexdigest(),
                    "version_rows": len(rows), "numeric_rows": usable,
                    "unique_target_dates": len({r["target_date"] for r in rows})}
        out.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    else:
        rows = [json.loads(line) for line in Path(args.input).read_text(encoding="utf-8").splitlines() if line.strip()]
        selected = {}
        for row in rows:
            if row.get("value") is None or not row.get("completed_day"):
                continue
            key = row["target_date"]
            if key not in selected or row.get("publication_utc", "") > selected[key].get("publication_utc", ""):
                selected[key] = row
        out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as f:
            for date in sorted(selected): f.write(json.dumps(selected[date], sort_keys=True) + "\n")
        out.with_suffix(".manifest.json").write_text(json.dumps({
            "source_file": args.input, "version_rows": len(rows), "selected_completed_dates": len(selected),
            "selection": "latest publication among completed YESTERDAY reports with numeric maximum"
        }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
