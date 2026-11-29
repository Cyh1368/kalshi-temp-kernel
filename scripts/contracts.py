"""Validate event partitions, governing outcomes, and matched cutoff quotes."""

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from design import END, START, QUOTE_MAX_AGE_MINUTES
from stations import DOMESTIC_SERIES


def utc(value):
    if not value:
        return None
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError(f"Timestamp lacks timezone: {value}")
    return timestamp


def expiration(raw):
    try:
        value = Decimal(raw)
    except (InvalidOperation, TypeError):
        return None
    if not value.is_finite() or value != value.to_integral_value():
        return None
    return int(value)


def integer_bounds(market, nws_fahrenheit=False):
    floor = market.get("floor_strike")
    cap = market.get("cap_strike")
    primary = market.get("rules_primary", "").lower().replace("−", "-")
    declared_fahrenheit = "fahrenheit" in primary or "°f" in primary
    inherited_fahrenheit = (nws_fahrenheit and "national weather service" in primary
                            and ("climatological" in primary or "climate report" in primary)
                            and "celsius" not in primary)
    if not (declared_fahrenheit or inherited_fahrenheit):
        raise ValueError("unknown temperature units")
    strike = market.get("strike_type")
    if strike is None:
        # Some legacy markets carry strike values only in the binding text.
        number = r"([+-]?\d+(?:\.\d+)?)"
        if match := re.search(r"less than\s+" + number + r"\s*°", primary):
            strike, cap = "less", float(match[1])
        elif match := re.search(r"greater than\s+" + number + r"\s*°", primary):
            strike, floor = "greater", float(match[1])
        elif match := re.search(r"between\s+" + number +
                                r"\s*°?\s*(?:-|to|and)\s*" + number + r"\s*°", primary):
            strike, floor, cap = "between", float(match[1]), float(match[2])
    if strike == "less" and cap is not None and "less than" in primary:
        return None, math.ceil(cap) - 1
    if strike == "greater" and floor is not None and "greater than" in primary:
        return math.floor(floor) + 1, None
    if strike == "between" and floor is not None and cap is not None and "between" in primary:
        return math.ceil(floor), math.floor(cap)
    raise ValueError("unsupported strike convention")


def inside(value, lower, upper):
    return (lower is None or value >= lower) and (upper is None or value <= upper)


def coherent_partition(bins):
    if not bins or bins[0]["lower_f"] is not None or bins[-1]["upper_f"] is not None:
        return False
    for left, right in zip(bins, bins[1:]):
        if left["upper_f"] is None or right["lower_f"] != left["upper_f"] + 1:
            return False
    return all(b["lower_f"] is None or b["upper_f"] is None or
               b["lower_f"] <= b["upper_f"] for b in bins)


def target_date(event):
    ticker = event["event_ticker"]
    day = ticker.rsplit("-", 1)[-1]
    if not re.fullmatch(r"\d{2}[A-Z]{3}\d{2}", day):
        return None
    return datetime.strptime(day, "%y%b%d").date().isoformat()


def parse_event(event, rows, cutoff, station_id, snapshot=None):
    event_key = event["event_ticker"]
    source_records = event.get("settlement_sources") or []
    source = source_records[0].get("name") if len(source_records) == 1 else None
    output = {"event_ticker": event_key, "station_id": station_id,
              "target_date": target_date(event), "source": source, "rule_snapshot": snapshot,
              "cutoff_utc": cutoff.isoformat() if cutoff else None, "bins": []}
    if not source:
        return {**output, "exclusion_reason": "unverified_event_source"}
    nws_source = "nws" in source.lower() or "national weather service" in source.lower()
    expected_cli = "CLI" + station_id[1:] if station_id in DOMESTIC_SERIES else None
    output["settlement_station_id"] = expected_cli
    output["rule_version"] = ("domestic_nws_cli_completed_report" if nws_source
                              else "domestic_twc_first_nonpreliminary_report")
    if not event.get("mutually_exclusive") or not rows:
        return {**output, "exclusion_reason": "missing_exclusive_event_or_bins"}
    for market in rows:
        primary = market.get("rules_primary", "").lower()
        explicit_stations = set(re.findall(
            r"\bCLI[A-Z]{3}\b",
            (market.get("rules_primary") or "") + "\n" + (market.get("rules_secondary") or "")
        ))
        if expected_cli and explicit_stations and explicit_stations != {expected_cli}:
            return {**output, "exclusion_reason": "rule_station_conflict"}
        if ("weather company" in source.lower()) != ("weather company" in primary):
            return {**output, "exclusion_reason": "market_event_source_conflict"}
        if nws_source and "national weather service" not in primary:
            return {**output, "exclusion_reason": "market_event_source_conflict"}
        try:
            lower, upper = integer_bounds(market, nws_fahrenheit=nws_source and station_id in DOMESTIC_SERIES)
        except ValueError:
            return {**output, "exclusion_reason": "unverified_strike_rules"}
        output["bins"].append({
            "market_ticker": market["ticker"], "lower_f": lower, "upper_f": upper,
            "original_floor": market.get("floor_strike"), "original_cap": market.get("cap_strike"),
            "strike_type": market.get("strike_type"),
            "lower_inclusive": lower is not None, "upper_inclusive": upper is not None,
            "result": market.get("result"), "status": market.get("status"),
            "open_utc": market.get("open_time"), "close_utc": market.get("close_time"),
            "settlement_utc": market.get("settlement_ts"),
            "expiration_value": expiration(market.get("expiration_value")),
            "payout": market.get("settlement_value_dollars"),
        })
    bins = sorted(output["bins"], key=lambda row: -math.inf if row["lower_f"] is None else row["lower_f"])
    output["bins"] = bins
    if not coherent_partition(bins):
        return {**output, "exclusion_reason": "nonpartition"}
    winners = [b for b in bins if b["result"] == "yes"]
    if (len(winners) != 1 or any(b["result"] not in ("yes", "no") or b["status"] not in
                               ("finalized", "settled") for b in bins)):
        return {**output, "exclusion_reason": "nonstandard_settlement"}
    if any(b["payout"] is not None and Decimal(b["payout"]) !=
           (1 if b["result"] == "yes" else 0) for b in bins):
        return {**output, "exclusion_reason": "nonbinary_payout"}
    output["winner"] = winners[0]["market_ticker"]
    output["exclusion_reason"] = None
    settlement = [utc(b["settlement_utc"]) for b in bins]
    if all(settlement):
        output["settlement_utc"] = max(settlement).isoformat()
        if cutoff:
            output["cutoff_to_settlement_hours"] = (max(settlement) - cutoff).total_seconds() / 3600
    values = {b["expiration_value"] for b in bins}
    if len(values) == 1 and None not in values:
        high = values.pop()
        if inside(high, winners[0]["lower_f"], winners[0]["upper_f"]):
            output["expiration_high_f"] = high
        else:
            output["exclusion_reason"] = "expiration_value_disagrees_with_winner"
    return output


def attach_quotes(event, observations):
    if not event.get("winner") or event["exclusion_reason"]:
        event["quote_exclusion_reason"] = "invalid_event"
        return
    cutoff = utc(event["cutoff_utc"])
    if cutoff is None:
        event["quote_exclusion_reason"] = "missing_cutoff"
        return
    count = 0
    for market in event["bins"]:
        opened, closed = utc(market["open_utc"]), utc(market["close_utc"])
        if opened is None or closed is None or not opened <= cutoff < closed:
            market["quote_exclusion_reason"] = "market_closed_at_cutoff"
            continue
        eligible = []
        for quote in observations.get(market["market_ticker"], []):
            end = utc(quote.get("observation_utc"))
            interval = quote.get("period_interval_minutes")
            if interval is None:
                interval = quote.get("period_interval")
            if not end or not interval or end > cutoff:
                continue
            beginning = end - timedelta(minutes=interval)
            if beginning < opened or cutoff - beginning > timedelta(minutes=QUOTE_MAX_AGE_MINUTES):
                continue
            bid, ask = quote.get("yes_bid"), quote.get("yes_ask")
            if bid is None or ask is None or not 0 <= bid <= ask <= 1:
                continue
            eligible.append((end, beginning, bid, ask))
        if not eligible:
            market["quote_exclusion_reason"] = "no_fresh_two_sided_quote"
            continue
        end, beginning, bid, ask = max(eligible)
        market["quote"] = {"interval_start_utc": beginning.isoformat(), "interval_end_utc": end.isoformat(),
                           "max_age_seconds": (cutoff - beginning).total_seconds(),
                           "bid": bid, "ask": ask, "midpoint": (bid + ask) / 2, "spread": ask - bid}
        count += 1
    event["eligible_quote_bins"] = count
    if count != len(event["bins"]):
        event["quote_exclusion_reason"] = "incomplete_quote_set"
        return
    total = sum(b["quote"]["midpoint"] for b in event["bins"])
    event["raw_midpoint_sum"] = total
    if total <= 0:
        event["quote_exclusion_reason"] = "zero_midpoint_sum"
        return
    for market in event["bins"]:
        market["quote"]["probability"] = market["quote"]["midpoint"] / total
    event["quote_exclusion_reason"] = None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metadata", nargs="+", type=Path)
    parser.add_argument("--weather", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--station", default="KBOS")
    args = parser.parse_args()
    station_days = {}
    for line in args.weather.read_text().splitlines():
        row = json.loads(line)
        if row["station_id"] == args.station:
            station_days[row["target_date"]] = row
    events = []
    for folder in args.metadata:
        metadata = json.loads((folder / "raw_events.json").read_text())["events"]
        markets = defaultdict(dict)
        quotes = defaultdict(list)
        for name in ("raw_markets_live.json", "raw_markets_historical.json"):
            for market in json.loads((folder / name).read_text())["markets"]:
                markets[market["event_ticker"]][market["ticker"]] = market
        for path in sorted(folder.glob("quotes_*.json")):
            if path.stem.endswith("_manifest"):
                continue
            match = re.fullmatch(r"quotes_(\d+)m", path.stem)
            if match:
                period = int(match.group(1))
            else:
                manifest = path.with_name(path.stem + "_manifest.json")
                if not manifest.exists():
                    continue
                period = json.loads(manifest.read_text())["period_interval_minutes"]
            for observation in json.loads(path.read_text()):
                observation["period_interval_minutes"] = period
                quotes[observation["market_ticker"]].append(observation)
        for event in metadata:
            day = target_date(event)
            if not day or not START <= day <= END:
                continue
            weather = station_days.get(day) or {}
            rows = markets[event["event_ticker"]]
            parsed = parse_event(event, rows.values(), utc(weather.get("cutoff_utc")),
                                 args.station, str(folder / "raw_events.json"))
            attach_quotes(parsed, quotes)
            events.append(parsed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w") as handle:
        for event in sorted(events, key=lambda row: (row["target_date"], row["event_ticker"])):
            handle.write(json.dumps(event, allow_nan=False) + "\n")
    print(Counter(event["exclusion_reason"] or "eligible" for event in events))
    print(Counter(event["quote_exclusion_reason"] or "eligible" for event in events))


if __name__ == "__main__":
    main()
