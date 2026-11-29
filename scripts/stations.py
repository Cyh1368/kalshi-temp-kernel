"""Station inventory crosswalk for the Kalshi daily-high study."""

from design import CUTOFF_LOCAL_HOUR, FORECAST_CYCLE_UTC, FORECAST_LAG_HOURS

DOMESTIC_SERIES = {
    "KBOS": ("KXHIGHTBOS",),
    "KEWR": ("KXHIGHTEWR",),
    "KLAX": ("KXHIGHLAX",),
    "KSDF": ("KXHIGHTSDF",),
    "KPHL": ("KXHIGHPHIL", "KXPHILHIGH"),
    "KDCA": ("KXHIGHTDC",),
    "KHOU": ("KXHIGHTHOU", "KXHOUHIGH", "KXHIGHOU", "KXHIGHHOU"),
    "KDEN": ("KXHIGHDEN", "KXDENHIGH", "KXHIGHTEMPDEN"),
    "KMSP": ("KXHIGHTMIN",),
    "KSAT": ("KXHIGHTSATX",),
    "KPHX": ("KXHIGHTPHX",),
    "KSEA": ("KXHIGHTSEA",),
    "KSFO": ("KXHIGHTSFO",),
    "KMSY": ("KXHIGHTNOLA",),
    "KMIA": ("KXHIGHMIA", "HIGHMIA"),
    "KAUS": ("KXHIGHAUS", "HIGHAUS"),
    "KATL": ("KXHIGHTATL",),
    "KNYC": ("KXHIGHNY", "HIGHNY"),
    "KSAN": ("KXHIGHTSAN", "KXHIGHTKSAN"),
    "KMDW": ("KXHIGHCHI", "HIGHCHI"),
    "KLAS": ("KXHIGHTLV",),
    "KTTN": ("KXHIGHTTTN",),
    "KOKC": ("KXHIGHTOKC",),
    "KDFW": ("KXHIGHTDAL",),
}

INTERNATIONAL_STATIONS = {
    "EHAM": ("Amsterdam", "Europe/Amsterdam"),
    "EBBR": ("Brussels", "Europe/Brussels"),
    "WSSS": ("Singapore", "Asia/Singapore"),
    "RKSI": ("Seoul", "Asia/Seoul"),
    "YSSY": ("Sydney", "Australia/Sydney"),
    "LFPG": ("Paris", "Europe/Paris"),
    "ZBAA": ("Beijing", "Asia/Shanghai"),
    "VABB": ("Mumbai", "Asia/Kolkata"),
    "LSGG": ("Geneva", "Europe/Zurich"),
    "RJTT": ("Tokyo", "Asia/Tokyo"),
    "LTFM": ("Istanbul", "Europe/Istanbul"),
    "MMMX": ("Mexico City", "America/Mexico_City"),
    "ZSPD": ("Shanghai", "Asia/Shanghai"),
    "EDDB": ("Berlin", "Europe/Berlin"),
    "SBGR": ("São Paulo", "America/Sao_Paulo"),
    "OMDB": ("Dubai", "Asia/Dubai"),
    "EDDF": ("Frankfurt", "Europe/Berlin"),
    "EGLL": ("London", "Europe/London"),
    "CYYZ": ("Toronto", "America/Toronto"),
    "VHHH": ("Hong Kong", "Asia/Hong_Kong"),
}


def domestic_settings(station_record):
    """Make the domestic climate-day configuration from the source crosswalk."""
    station_id = station_record["icao"]
    return {
        "station_id": station_id,
        "forecast_station_id": station_id,
        "settlement_station_id": "CLI" + station_record["cliId"],
        "outcome_station_id": "CLI" + station_record["cliId"],
        "timezone": station_record["timezone"],
        "reporting_window_local": [0, 24],
        "forecast_window_match": "contained_daytime_proxy",
        "cutoff_local_hour": CUTOFF_LOCAL_HOUR,
        "cycle_utc": FORECAST_CYCLE_UTC,
        "availability_lag_hours": FORECAST_LAG_HOURS,
        "forecast_issue_date_offset_days": -1,
        "require_completed_outcome": True,
        "outcome_source": "NWS CLI",
        "product": "GFS",
        "series": DOMESTIC_SERIES[station_id],
    }
