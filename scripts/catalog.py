"""Build the dated Kalshi daily-high station and series-alias inventory."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

STUDY_START = "2022-01-01"
STUDY_END = "2026-10-31"


def build_station_inventory(catalog_path: Path, out_path: Path) -> dict:
    """Join the full public series snapshot to the domestic alias crosswalk."""
    from market import save_json, event_day
    from stations import DOMESTIC_SERIES, INTERNATIONAL_STATIONS

    start, end = datetime.fromisoformat(STUDY_START).date(), datetime.fromisoformat(STUDY_END).date()
    payload = json.loads(catalog_path.read_text())
    discovered = {entry["ticker"]: entry for entry in payload["series"]}
    by_ticker = {ticker: station for station, tickers in DOMESTIC_SERIES.items()
                 for ticker in tickers}
    international_tickers = {f"KXHIGHT{icao}": (icao, *details)
                             for icao, details in INTERNATIONAL_STATIONS.items()}
    aggregate = {"KXCITIESWEATHER", "KXHIGHUS", "HIGHUS"}
    all_tickers = set(discovered) | set(by_ticker)
    records = []
    for ticker in sorted(all_tickers):
        item = discovered.get(ticker)
        station = by_ticker.get(ticker)
        intl = international_tickers.get(ticker)
        if station:
            scope = "domestic_physical_station"
            status = "discovered_daily" if item and item.get("frequency") == "daily" else "registry_alias_not_current_daily"
        elif intl:
            scope = "international_physical_station"
            status = "discovered_daily" if item else "registry_only"
        elif ticker in aggregate:
            scope, status = "aggregate_or_national", "discovered_daily"
        else:
            scope, status = "unmapped_daily_series", "discovered_daily"

        folder = Path("data/market") / ticker.lower()
        manifest_path = folder / "retrieval_manifest.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}
        markets_by_ticker = {}
        for filename in ("raw_markets_historical.json", "raw_markets_live.json"):
            path = folder / filename
            if path.exists():
                markets_by_ticker.update({m.get("ticker"): m for m in
                    json.loads(path.read_text()).get("markets", [])})
        unfiltered_event_ids = {m.get("event_ticker") for m in markets_by_ticker.values()
                                if m.get("event_ticker")}
        event_ids = set()
        study_market_count = 0
        for market in markets_by_ticker.values():
            day = event_day(market.get("event_ticker", ""))
            if day and start <= day <= end:
                event_ids.add(market.get("event_ticker"))
                study_market_count += 1
        dates = [day for event_id in event_ids if (day := event_day(event_id))]
        series_meta_path = folder / "raw_series.json"
        raw_meta = json.loads(series_meta_path.read_text()).get("series", {}) if series_meta_path.exists() else {}
        sources = (item or {}).get("settlement_sources") or raw_meta.get("settlement_sources", [])
        records.append({
            "series_ticker": ticker, "title": (item or raw_meta).get("title"),
            "frequency": (item or raw_meta).get("frequency"), "scope": scope,
            "inventory_status": status, "domestic_station_id": station,
            "international_station_id": intl[0] if intl else None,
            "international_city": intl[1] if intl else None,
            "international_timezone": intl[2] if intl else None,
            "discovered_in_daily_catalog": item is not None,
            "settlement_sources": sources,
            "event_count_in_study_window": len(event_ids),
            "first_event_date_in_study_window": str(min(dates)) if dates else None,
            "last_event_date_in_study_window": str(max(dates)) if dates else None,
            "market_count_in_study_window": study_market_count,
            "api_event_count_unfiltered": len(unfiltered_event_ids),
            "api_market_count_unfiltered": len(markets_by_ticker),
            "api_markets_historical_unfiltered": manifest.get("counts", {}).get("markets_historical"),
            "api_markets_live_unfiltered": manifest.get("counts", {}).get("markets_live"),
            "series_metadata_retrieved": bool(manifest),
            "station_weather_ingested": False,
        })

    domestic = [record for record in records if record["scope"] == "domestic_physical_station"]
    station_groups = []
    for station in sorted(DOMESTIC_SERIES):
        aliases = [record for record in domestic if record["domestic_station_id"] == station]
        station_groups.append({"station_id": station, "series_aliases": aliases})
    counts = {
        "catalog_daily_high_series": len(discovered),
        "inventory_series_rows_including_historical_aliases": len(records),
        "domestic_physical_stations": len(station_groups),
        "domestic_series_and_aliases": len(domestic),
        "international_physical_series": sum(record["scope"] == "international_physical_station" for record in records),
        "aggregate_or_national_series": sum(record["scope"] == "aggregate_or_national" for record in records),
        "unmapped_daily_series": sum(record["scope"] == "unmapped_daily_series" for record in records),
    }
    result = {
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "study_window_inclusive": [STUDY_START, STUDY_END],
        "discovery_source": str(catalog_path),
        "discovery_method": "paginated Climate and Weather series snapshot; daily-frequency titles with high/max temperature wording; explicit station alias crosswalk supplements custom-frequency historical aliases",
        "counts": counts,
        "alias_policy": "The current and historical ticker aliases for a domestic physical station are grouped under one station_id. Registry-only aliases remain visible with their catalog and event coverage status.",
        "international_scope_note": "International series are included from the public catalog. This acquisition did not ingest their station weather observations.",
        "domestic_stations": station_groups,
        "other_series": [record for record in records if record["scope"] != "domestic_physical_station"],
    }
    save_json(out_path, result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path, help="complete daily_high_temperature_series.json snapshot")
    parser.add_argument("output", type=Path, help="station inventory JSON output path")
    args = parser.parse_args()
    result = build_station_inventory(args.catalog, args.output)
    print(json.dumps(result["counts"], indent=2))


if __name__ == "__main__":
    main()
