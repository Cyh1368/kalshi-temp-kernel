"""Versioned study choices shared by acquisition, scoring, and reports."""

START = "2022-01-01"
END = "2026-10-31"
HOLDOUT_START = "2025-11-01"
FORECAST_PRODUCT = "GFS MAV"
FORECAST_CYCLE_UTC = 12
FORECAST_LAG_HOURS = 5
CUTOFF_LOCAL_HOUR = 16
QUOTE_MAX_AGE_MINUTES = 60
SIGMA_FLOOR = 0.25
ERROR_BANDWIDTHS = (0.75, 1.5, 3.0)
PREDICTOR_BANDWIDTHS = (0.5, 1.0, 2.0)
LASSO_ALPHAS = (0.01, 0.1, 0.5)
FOLDS = 4
THRESHOLD_MIN = -50
THRESHOLD_MAX = 125
LOG_FLOOR = 1e-12
SEED = 4710
BOOTSTRAP_BLOCK_DAYS = 7
MIN_WEATHER_TRAIN_DAYS = 365
MIN_WEATHER_HOLDOUT_DAYS = 270
MIN_CONTRACT_DAYS = 90
MIN_MARKET_DAYS = 60

BOSTON = {
    "station_id": "KBOS",
    "forecast_station_id": "KBOS",
    "settlement_station_id": "CLIBOS",
    "local_tz": "America/New_York",
    "utc_offset_standard": -5,
    "coordinates": [42.3630, -71.0064],
    "series": ["KXHIGHTBOS"],
    "rule_change": "2026-08-14",
}
