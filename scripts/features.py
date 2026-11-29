"""Attach same-issue MOS predictors to frozen station-days."""

import argparse
import csv
import json
from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from statistics import mean

from weather import _utc

# Category scores represent increasing sky coverage on a fixed zero-to-one scale.
CLOUD_SCORE = {"CL": 0.0, "FW": 0.125, "SC": 0.375, "BK": 0.75, "OV": 1.0}


def number(value, minimum, maximum):
    try:
        decoded = float(value)
    except (TypeError, ValueError):
        return None
    return decoded if minimum <= decoded <= maximum else None


def augment(station_days, mos_rows):
    by_issue = defaultdict(list)
    for row in mos_rows:
        if row["runtime"][11:13] != "12":
            continue
        init, valid = _utc(row["runtime"]), _utc(row["ftime"])
        by_issue[(row["station"].upper(), init)].append(
            (valid, row.get("cld"), row.get("dpt"), row.get("p12"))
        )

    for day in station_days:
        start, end = (_utc(day.get(key)) for key in ("forecast_valid_start_utc", "forecast_valid_end_utc"))
        values = defaultdict(list)
        if start and end:
            issue = _utc(day["issue_utc"])
            for valid, cloud, dewpoint, precip in by_issue[(day["station_id"], issue)]:
                if start <= valid < end:
                    values["cloud_cover"].append(CLOUD_SCORE.get((cloud or "").strip()))
                    values["dew_point_f"].append(number(dewpoint, -100, 120))
                # P12 covers the 12 hours ending at the timestamp. Use the
                # window whose midpoint falls in the forecast daytime window.
                if start <= valid - timedelta(hours=6) < end:
                    values["precip_probability"].append(number(precip, 0, 100))
        features = {}
        for name in ("cloud_cover", "dew_point_f", "precip_probability"):
            valid_values = [value for value in values[name] if value is not None]
            minimum_count = 1 if name == "precip_probability" else 3
            features[name] = mean(valid_values) if len(valid_values) >= minimum_count else None
        yield {**day, **features}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("station_days", type=Path)
    parser.add_argument("mos", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.station_days.open() as days, args.mos.open() as mos, args.output.open("w") as output:
        for row in augment((json.loads(line) for line in days), csv.DictReader(mos)):
            output.write(json.dumps(row, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
