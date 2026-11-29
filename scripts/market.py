#!/usr/bin/env python3
"""Download and normalize public Kalshi daily-temperature market data.

Raw endpoint responses are saved verbatim as JSON.  Public candles expose
interval bid/ask summaries, not historical order-book snapshots; their
``end_period_ts`` is retained as the observation time.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import time
import random
from zoneinfo import ZoneInfo
from pathlib import Path
from typing import Any, Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://external-api.kalshi.com/trade-api/v2"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "market"


def get_json(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    url = API + path
    if params:
        url += "?" + urlencode({k: v for k, v in params.items() if v is not None})
    req = Request(url, headers={"User-Agent": "temperature-kde-study/0.1"})
    for attempt in range(8):
        try:
            with urlopen(req, timeout=45) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code != 429 or attempt == 7:
                raise RuntimeError(f"Kalshi request failed: {url}: {exc}") from exc
            retry_after = exc.headers.get("Retry-After")
            time.sleep(float(retry_after) if retry_after else min(60.0, 2 ** attempt + random.random()))
        except (URLError, TimeoutError) as exc:
            if attempt == 7:
                raise RuntimeError(f"Kalshi request failed: {url}: {exc}") from exc
            time.sleep(min(60.0, 2 ** attempt + random.random()))
        time.sleep(0.2)
    raise AssertionError("unreachable")


def pages(path: str, params: dict[str, Any], collection: str) -> list[dict[str, Any]]:
    """Read a cursor-paginated listing and deduplicate by the primary ticker."""
    result: list[dict[str, Any]] = []
    cursor = None
    while True:
        query = dict(params)
        if cursor:
            query["cursor"] = cursor
        body = get_json(path, query)
        result.extend(body.get(collection, []))
        cursor = body.get("cursor")
        if not cursor:
            break
    key = "event_ticker" if collection == "events" else "ticker"
    return list({item.get(key, json.dumps(item, sort_keys=True)): item for item in result}.values())


def save_json(path: Path, obj: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def retrieve_series(series: str, start_ts: int | None = None,
                    end_ts: int | None = None, out_dir: Path = OUT) -> dict[str, Any]:
    """Fetch events, market metadata (live + archived), and save raw responses."""
    series = series.upper()
    stamp = dt.datetime.now(dt.timezone.utc).isoformat()
    info = get_json(f"/series/{series}")
    events = pages("/events", {"series_ticker": series, "limit": 200,
                               "with_nested_markets": "true"}, "events")
    live_markets = pages("/markets", {"series_ticker": series, "limit": 1000,
                                      "mve_filter": "exclude"}, "markets")
    hist_params: dict[str, Any] = {"series_ticker": series, "limit": 1000}
    if start_ts is not None:
        hist_params["min_settled_ts"] = start_ts
    if end_ts is not None:
        hist_params["max_settled_ts"] = end_ts
    historical = pages("/historical/markets", hist_params, "markets")
    target = out_dir / series.lower()
    raw_hashes = {}
    for name, payload in (("series", info), ("events", {"events": events}),
                          ("markets_live", {"markets": live_markets}),
                          ("markets_historical", {"markets": historical})):
        raw_hashes[name] = save_json(target / f"raw_{name}.json", payload)
    # Normalized tables retain source fields verbatim while exposing analysis keys.
    event_table = []
    for event in events:
        event_table.append({
            "event_ticker": event.get("event_ticker"),
            "series_ticker": event.get("series_ticker", series),
            "strike_date_utc": event.get("strike_date"),
            "event_date_text": event.get("sub_title"),
            "event_title": event.get("title"),
            "mutually_exclusive": event.get("mutually_exclusive"),
            "settlement_sources": event.get("settlement_sources", []),
            "last_updated_utc": event.get("last_updated_ts"),
            "event_metadata_raw": event,
        })
    markets = {m.get("ticker"): m for m in [*historical, *live_markets]}
    normalized_markets = [normalize_market(m) for m in markets.values()]
    raw_hashes["normalized_events"] = save_json(target / "events_normalized.json", event_table)
    raw_hashes["normalized_markets"] = save_json(target / "markets_normalized.json", normalized_markets)
    manifest = {
        "retrieved_utc": stamp,
        "api_base": API,
        "series_ticker": series,
        "query": {"start_ts": start_ts, "end_ts": end_ts},
        "counts": {"events": len(events), "markets_live": len(live_markets),
                   "markets_historical": len(historical)},
        "sha256": raw_hashes,
        "source_note": "Historical markets and live endpoints both queried; deduplicated by ticker downstream.",
    }
    save_json(target / "retrieval_manifest.json", manifest)
    return manifest


def iter_markets(series_dir: Path) -> Iterable[dict[str, Any]]:
    by_ticker: dict[str, dict[str, Any]] = {}
    for name in ("raw_markets_live.json", "raw_markets_historical.json"):
        path = series_dir / name
        if path.exists():
            for market in json.loads(path.read_text()).get("markets", []):
                by_ticker[market["ticker"]] = market
    return by_ticker.values()


def quote_rows(ticker: str, candles: list[dict[str, Any]], *,
               cutoff_ts: int | None = None, freshness_seconds: int | None = None,
               source: str = "kalshi_candlestick") -> list[dict[str, Any]]:
    """Normalize YES bid/ask candle closes with interval-end UTC timestamp.

    A candle represents a period summary. Close values are used as the final
    interval observation; quotes are never assigned a timestamp before the
    reported interval end. Freshness is measured from interval end to cutoff.
    """
    rows = []
    for candle in candles:
        ts = int(candle["end_period_ts"])
        bid = _float(candle.get("yes_bid", {}).get("close_dollars", candle.get("yes_bid", {}).get("close")))
        ask = _float(candle.get("yes_ask", {}).get("close_dollars", candle.get("yes_ask", {}).get("close")))
        age = None if cutoff_ts is None else cutoff_ts - ts
        reason = None
        if bid is None or ask is None:
            reason = "missing_bid_or_ask"
        elif not (0 <= bid <= 1 and 0 <= ask <= 1):
            reason = "price_out_of_range"
        elif bid > ask:
            reason = "crossed_quote"
        elif cutoff_ts is not None and ts > cutoff_ts:
            reason = "after_cutoff"
        elif freshness_seconds is not None and age is not None and age > freshness_seconds:
            reason = "stale"
        rows.append({"market_ticker": ticker, "observation_ts": ts,
                     "observation_utc": dt.datetime.fromtimestamp(ts, dt.timezone.utc).isoformat(),
                     "period_end_ts": ts, "yes_bid": bid, "yes_ask": ask,
                     "yes_mid": None if bid is None or ask is None else (bid + ask) / 2,
                     "spread": None if bid is None or ask is None else ask - bid,
                     "quote_source": source, "age_seconds_at_cutoff": age,
                     "eligible": reason is None, "exclusion_reason": reason})
    return rows


def _float(v: Any) -> float | None:
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return None


def parse_bin_bounds(subtitle: str) -> dict[str, Any]:
    """Parse common integer Fahrenheit bin labels; bounds are continuous cutpoints.

    Strict/inclusive wording is parsed from rules separately; these bounds
    encode the nearest-integer observation convention (half-degree edges).
    """
    text = subtitle.replace("−", "-").replace("°", "")
    nums = [int(x) for x in re.findall(r"-?\d+", text)]
    low = text.lower()
    if not nums:
        return {"lower_f": None, "upper_f": None, "parse_status": "unparsed"}
    if "or below" in low or "or lower" in low or "or less" in low or "or under" in low:
        return {"lower_f": None, "upper_f": nums[0] + 0.5,
                "lower_inclusive": False, "upper_inclusive": False, "parse_status": "ok"}
    if "or above" in low or "or higher" in low or "or more" in low or "or over" in low:
        return {"lower_f": nums[0] - 0.5, "upper_f": None,
                "lower_inclusive": True, "upper_inclusive": False, "parse_status": "ok"}
    if len(nums) >= 2:
        return {"lower_f": nums[0] - 0.5, "upper_f": nums[1] + 0.5,
                "lower_inclusive": True, "upper_inclusive": False, "parse_status": "ok"}
    return {"lower_f": nums[0] - 0.5, "upper_f": nums[0] + 0.5,
            "lower_inclusive": True, "upper_inclusive": False, "parse_status": "ok"}


def normalize_market(market: dict[str, Any]) -> dict[str, Any]:
    subtitle = market.get("yes_sub_title") or market.get("subtitle") or market.get("title", "")
    return {
        "market_ticker": market.get("ticker"), "event_ticker": market.get("event_ticker"),
        "series_ticker": market.get("series_ticker"), "subtitle": subtitle,
        **parse_bin_bounds(subtitle),
        "open_time_utc": market.get("open_time"), "close_time_utc": market.get("close_time"),
        "settlement_time_utc": market.get("settlement_ts"),
        "settlement_result": market.get("result"), "status": market.get("status"),
        "settlement_value_raw": market.get("settlement_value_dollars"),
        "expiration_value_raw": market.get("expiration_value"),
        "settlement_ts_raw": market.get("settlement_ts"),
        "strike_type": market.get("strike_type"),
        "floor_strike": market.get("floor_strike"), "cap_strike": market.get("cap_strike"),
        "functional_strike": market.get("functional_strike"),
        "settlement_bounds_type": market.get("settlement_bounds_type"),
        "rules_primary": market.get("rules_primary"), "rules_secondary": market.get("rules_secondary"),
        "is_provisional": market.get("is_provisional"),
    }


def fetch_candles(ticker: str, start_ts: int, end_ts: int, interval: int = 60) -> list[dict[str, Any]]:
    """Get candles from live and historical surfaces, merging by end timestamp."""
    if interval not in (1, 60, 1440):
        raise ValueError("period_interval must be 1, 60, or 1440 minutes")
    all_rows: dict[int, dict[str, Any]] = {}
    for prefix in ("/markets", "/historical/markets"):
        try:
            data = get_json(f"{prefix}/{ticker}/candlesticks", {
                "start_ts": start_ts, "end_ts": end_ts, "period_interval": interval})
        except RuntimeError:
            continue
        for candle in data.get("candlesticks", []):
            all_rows[int(candle["end_period_ts"])] = candle
    return [all_rows[k] for k in sorted(all_rows)]


def discover_temperature_series(out_dir: Path = OUT) -> list[dict[str, Any]]:
    """Snapshot the public weather category and return daily high-temperature series."""
    # The category listing is cursor paginated. Preserve each raw page so the
    # inventory can be reproduced and does not silently omit older aliases.
    series: list[dict[str, Any]] = []
    cursor = None
    raw_pages = []
    while True:
        params: dict[str, Any] = {"category": "Climate and Weather",
                                  "include_product_metadata": "true", "limit": 200}
        if cursor:
            params["cursor"] = cursor
        response = get_json("/series", params)
        raw_pages.append(response)
        series.extend(response.get("series", []))
        cursor = response.get("cursor")
        if not cursor:
            break
    # Deduplicate by ticker, retaining the most recent occurrence.
    series = list({item["ticker"]: item for item in series}.values())
    save_json(out_dir / "series_climate_weather_raw.json", {"pages": raw_pages,
        "series": series, "page_count": len(raw_pages)})
    candidates = []
    for item in series:
        text = " ".join([str(item.get("ticker", "")), str(item.get("title", "")),
                          *map(str, item.get("tags") or [])]).lower()
        title = str(item.get("title", "")).lower()
        if (item.get("frequency") == "daily" and "temp" in text
                and re.search(r"high|max", title)
                and not re.search(r"low|minimum", title)):
            candidates.append(item)
    save_json(out_dir / "daily_high_temperature_series.json", {
        "discovered_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": API + "/series?category=Climate%20and%20Weather",
        "discovery_method": "exact category; title or tags contain temperature and at least one of high/maximum/daily",
        "series": candidates,
    })
    return candidates


def series_coverage_catalog(out_dir: Path = OUT) -> list[dict[str, Any]]:
    """Inventory public daily-high series and market event coverage by ticker."""
    inventory = json.loads((out_dir / "daily_high_temperature_series.json").read_text())["series"]
    coverage = []
    for item in inventory:
        ticker = item["ticker"]
        live = pages("/markets", {"series_ticker": ticker, "limit": 1000,
                                   "mve_filter": "exclude"}, "markets")
        hist = pages("/historical/markets", {"series_ticker": ticker, "limit": 1000}, "markets")
        all_markets = {m["ticker"]: m for m in [*hist, *live]}
        events: dict[str, list[dict[str, Any]]] = {}
        for market in all_markets.values():
            events.setdefault(market.get("event_ticker", ""), []).append(market)
        days = [event_day(e) for e in events]
        days = [d for d in days if d]
        coverage.append({
            "series_ticker": ticker, "series_title": item.get("title"),
            "frequency": item.get("frequency"),
            "series_level_settlement_sources": item.get("settlement_sources", []),
            "event_count": len(events), "market_count": len(all_markets),
            "first_event_date": str(min(days)) if days else None,
            "last_event_date": str(max(days)) if days else None,
            "events_with_yes_or_no_result": sum(any(m.get("result") in ("yes", "no") for m in ms)
                                                 for ms in events.values()),
            "markets_by_event": {e: len(ms) for e, ms in sorted(events.items())},
        })
        time.sleep(0.3)
    save_json(out_dir / "daily_high_series_coverage.json", {
        "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": "Kalshi public series catalog plus live and historical markets endpoints",
        "series_count": len(coverage), "coverage": coverage,
    })
    return coverage


def download_quotes(series: str, start_ts: int, end_ts: int, *, interval: int = 60,
                    out_dir: Path = OUT) -> int:
    folder = out_dir / series.lower()
    rows = []
    for market in iter_markets(folder):
        candles = fetch_candles(market["ticker"], start_ts, end_ts, interval)
        save_json(folder / "candles" / f"{market['ticker']}.json",
                  {"ticker": market["ticker"], "period_interval": interval,
                   "start_ts": start_ts, "end_ts": end_ts, "candlesticks": candles})
        rows.extend(quote_rows(market["ticker"], candles))
        time.sleep(0.05)
    save_json(folder / f"quotes_{interval}m.json", rows)
    return len(rows)


def event_day(event_ticker: str) -> dt.date | None:
    match = re.search(r"-(\d{2})([A-Z]{3})(\d{2})$", event_ticker)
    if not match:
        return None
    try:
        return dt.datetime.strptime("20" + match.group(1) + match.group(2) + match.group(3),
                                    "%Y%b%d").date()
    except ValueError:
        return None


def fetch_event_candles(tickers: list[str], start_ts: int, end_ts: int,
                        interval: int = 60) -> dict[str, list[dict[str, Any]]]:
    """Fetch archived same-window candles once per market ticker.

    Batch candles are empty for archived events, so use the historical route
    directly and avoid an extra known-empty request.
    """
    if not tickers:
        return {}
    result: dict[str, list[dict[str, Any]]] = {t: [] for t in tickers}
    for ticker in tickers:
        try:
            body = get_json(f"/historical/markets/{ticker}/candlesticks", {
                "start_ts": start_ts, "end_ts": end_ts, "period_interval": interval})
            result[ticker] = body.get("candlesticks", [])
        except RuntimeError:
            result[ticker] = []
        time.sleep(0.05)
    return result


def download_cutoff_quotes(series: str, first_date: dt.date, last_date: dt.date, *,
                           local_hour: int = 16, freshness_seconds: int = 3600,
                           interval: int = 60, timezone_name: str = "America/New_York",
                           sample_max: int | None = None,
                           min_candidate_days: int = 0,
                           out_dir: Path = OUT) -> int:
    """Save a narrow interval around each event's fixed prior-day cutoff."""
    folder = out_dir / series.lower()
    markets_by_event: dict[str, list[dict[str, Any]]] = {}
    for market in iter_markets(folder):
        event = market.get("event_ticker", "")
        day = event_day(event)
        if day and first_date <= day <= last_date:
            markets_by_event.setdefault(event, []).append(market)
    normalized = []
    raw_manifest = []
    event_cache = folder / f"quotes_cutoff_{first_date}_{last_date}_events"
    event_cache.mkdir(parents=True, exist_ok=True)
    zone = ZoneInfo(timezone_name)
    def as_ts(value: Any) -> int | None:
        try:
            return int(dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except (AttributeError, TypeError, ValueError):
            return None
    candidates = []
    not_open_count = 0
    for event, markets in markets_by_event.items():
        target = event_day(event)
        cutoff = dt.datetime.combine(target - dt.timedelta(days=1),
            dt.time(hour=local_hour), tzinfo=zone)
        cutoff_ts_candidate = int(cutoff.timestamp())
        open_at_cutoff = bool(markets) and all(
            as_ts(m.get("open_time")) is not None and as_ts(m.get("close_time")) is not None and
            as_ts(m.get("open_time")) <= cutoff_ts_candidate <= as_ts(m.get("close_time"))
            for m in markets)
        if open_at_cutoff:
            candidates.append((target, event, markets))
        else:
            not_open_count += 1
    candidates.sort(key=lambda x: (x[0], x[1]))
    candidate_count = len(candidates)
    if candidate_count < min_candidate_days:
        candidates = []
    elif sample_max and candidate_count > sample_max:
        indexes = [round(i * (candidate_count - 1) / (sample_max - 1))
                   for i in range(sample_max)] if sample_max > 1 else [candidate_count // 2]
        candidates = [candidates[i] for i in indexes]
    for target, event, markets in candidates:
        local_cutoff = dt.datetime.combine(target - dt.timedelta(days=1),
            dt.time(hour=local_hour), tzinfo=zone)
        cutoff_ts = int(local_cutoff.timestamp())
        start_ts = cutoff_ts - freshness_seconds
        ticks = sorted({m["ticker"] for m in markets})
        event_path = event_cache / f"{event}.json"
        cached = None
        if event_path.exists():
            cached = json.loads(event_path.read_text())
        else:
            # Reuse an identical cutoff response cached under an earlier date
            # range, such as the full Boston archive run.
            for other_path in folder.glob(f"quotes_cutoff_*_events/{event}.json"):
                if other_path == event_path:
                    continue
                try:
                    body = json.loads(other_path.read_text())
                    if body.get("start_ts") == start_ts and body.get("end_ts") == cutoff_ts and body.get("period_interval", interval) == interval:
                        cached = body
                        break
                except (OSError, json.JSONDecodeError):
                    continue
        if cached is not None:
            raw = cached.get("markets", {})
        else:
            raw = fetch_event_candles(ticks, start_ts, cutoff_ts, interval)
            save_json(event_path, {"event_ticker": event, "start_ts": start_ts,
                                   "end_ts": cutoff_ts, "period_interval": interval,
                                   "markets": raw})
        raw_manifest.append({"event_ticker": event, "cutoff_local": local_cutoff.isoformat(),
                             "cutoff_utc": local_cutoff.astimezone(dt.timezone.utc).isoformat(),
                             "start_ts": start_ts, "end_ts": cutoff_ts,
                             "market_count": len(ticks),
                             "markets_with_candles": sum(bool(v) for v in raw.values())})
        for ticker, candles in raw.items():
            normalized.extend(quote_rows(ticker, candles, cutoff_ts=cutoff_ts,
                freshness_seconds=freshness_seconds))
        time.sleep(0.25)
    save_json(folder / f"quotes_cutoff_{first_date}_{last_date}.json", normalized)
    complete_events = {entry["event_ticker"] for entry in raw_manifest
                       if entry["markets_with_candles"] == entry["market_count"]}
    eligible_events = {event for event in complete_events
                       if all(any(q["market_ticker"] == m["ticker"] and q["eligible"]
                                 for q in normalized) for m in markets_by_event[event])}
    save_json(folder / f"quotes_cutoff_{first_date}_{last_date}_manifest.json", {
        "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "series_ticker": series, "date_range_inclusive": [str(first_date), str(last_date)],
        "cutoff_local_hour_previous_day": local_hour, "timezone": timezone_name,
        "freshness_seconds": freshness_seconds, "period_interval_minutes": interval,
        "interval_selection": "window [cutoff-60m, cutoff], only candle periods ending by cutoff",
        "sampling": {"method": "evenly spaced target dates after requiring every bin open at prior-day cutoff",
                     "candidate_event_count": candidate_count,
                     "min_candidate_days": min_candidate_days,
                     "sample_max": sample_max,
                     "selected_event_count": len(raw_manifest),
                     "selected_event_dates": [str(x[0]) for x in candidates],
                     "not_open_or_missing_times_count": not_open_count,
                     "candidate_threshold_met": candidate_count >= min_candidate_days},
        "coverage": {"attempted_events": len(raw_manifest),
                     "events_with_all_market_candles": len(complete_events),
                     "events_with_all_eligible_quotes": len(eligible_events),
                     "quote_rows": len(normalized),
                     "eligible_quote_rows": sum(bool(q["eligible"]) for q in normalized)},
        "events": raw_manifest,
    })
    return len(normalized)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    d = sub.add_parser("discover", help="download series/event/market metadata")
    d.add_argument("series", nargs="+", help="Kalshi series tickers")
    d.add_argument("--start-ts", type=int)
    d.add_argument("--end-ts", type=int)
    sub.add_parser("inventory", help="snapshot daily high temperature series in weather category")
    sub.add_parser("catalog", help="count events and market coverage for every inventoried daily-high series")
    q = sub.add_parser("quotes", help="download historical/live candle quotes for saved markets")
    q.add_argument("series")
    q.add_argument("--start-ts", type=int, required=True)
    q.add_argument("--end-ts", type=int, required=True)
    q.add_argument("--interval", type=int, choices=(1, 60, 1440), default=60)
    w = sub.add_parser("cutoff-quotes", help="download narrow per-event prior-day cutoff candles")
    w.add_argument("series")
    w.add_argument("--first-date", required=True, help="inclusive YYYY-MM-DD")
    w.add_argument("--last-date", required=True, help="inclusive YYYY-MM-DD")
    w.add_argument("--cutoff-hour", type=int, default=16)
    w.add_argument("--freshness-seconds", type=int, default=3600)
    w.add_argument("--sample-max", type=int)
    w.add_argument("--min-candidate-days", type=int, default=0)
    w.add_argument("--timezone", default="America/New_York")
    a = p.parse_args()
    if a.command == "discover":
        for series in a.series:
            print(json.dumps(retrieve_series(series, a.start_ts, a.end_ts), indent=2))
    elif a.command == "quotes":
        print(f"saved {download_quotes(a.series.upper(), a.start_ts, a.end_ts, interval=a.interval)} quote rows")
    elif a.command == "cutoff-quotes":
        n = download_cutoff_quotes(a.series.upper(), dt.date.fromisoformat(a.first_date),
            dt.date.fromisoformat(a.last_date), local_hour=a.cutoff_hour,
            freshness_seconds=a.freshness_seconds, sample_max=a.sample_max,
            min_candidate_days=a.min_candidate_days, timezone_name=a.timezone)
        print(f"saved {n} quote rows")
    elif a.command == "catalog":
        coverage = series_coverage_catalog()
        print(json.dumps({"series_count": len(coverage), "coverage_file": str(OUT / "daily_high_series_coverage.json")}, indent=2))
    else:
        found = discover_temperature_series()
        print(json.dumps({"candidate_count": len(found), "series": [
            {"ticker": x.get("ticker"), "title": x.get("title"),
             "frequency": x.get("frequency"), "settlement_sources": x.get("settlement_sources")}
            for x in found]}, indent=2))


if __name__ == "__main__":
    main()
