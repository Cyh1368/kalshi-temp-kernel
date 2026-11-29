"""Run station-level weather and settlement evaluation on cached public inputs."""

import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from stations import DOMESTIC_SERIES

SCRIPTS = Path(__file__).resolve().parent


def run_script(script, args, log):
    env = dict(os.environ)
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                   stdout=log, stderr=log, check=True, env=env)


def station_job(station, args):
    weather = args.weather_root / station / "station_days.jsonl"
    folders = [args.market_root / s.lower() for s in DOMESTIC_SERIES[station]]
    market_dirs = [d for d in folders if all((d / f"raw_{name}.json").is_file()
                                         for name in ("events", "markets_live", "markets_historical"))]
    status = {"station": station, "weather_file": str(weather),
              "market_series": [d.name.upper() for d in market_dirs],
              "missing_market_series": [d.name.upper() for d in folders if d not in market_dirs]}
    if not weather.is_file():
        return {**status, "status": "missing_station_weather"}
    output = args.output / station
    output.mkdir(parents=True, exist_ok=True)
    with (output / "run.log").open("w") as log:
        try:
            augmented = output / "station_days_with_features.jsonl"
            weather_summary = output / "weather" / "summary.json"
            if args.reuse_weather and augmented.is_file() and weather_summary.is_file():
                weather = augmented
            else:
                raw_mos = sorted(weather.parent.glob("*_gfs_mos_*.csv"))
                if len(raw_mos) == 1:
                    run_script("features.py", [weather, raw_mos[0], augmented], log)
                    weather = augmented
                run_script("evaluate.py", [weather, "--output-dir", output / "weather"], log)
            if not market_dirs:
                return {**status, "status": "weather_only_missing_market_metadata"}
            event_path = output / "events.jsonl"
            governing = output / "governing.jsonl"
            run_script("contracts.py", [*market_dirs, "--weather", weather, "--station", station,
                                        "--output", event_path], log)
            run_script("settlement.py", [weather, event_path, args.twc, governing], log)
            run_script("evaluate.py", [governing, "--cohort", "governing_exact",
                                       "--output-dir", output / "governing_weather"], log)
            run_script("score_contracts.py",
                       [weather, event_path, weather_summary,
                        "--verified-labels", governing, "--output-dir", output / "contracts"], log)
            run_script("coverage.py", ["--weather", weather, "--events", event_path,
                                        "--governing", governing, "--output",
                                        output / "month-coverage.csv"], log)
        except subprocess.CalledProcessError as exc:
            return {**status, "status": "error", "command": exc.cmd, "log": str(log.name)}
    return {**status, "status": "processed"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stations", nargs="+", choices=tuple(DOMESTIC_SERIES))
    parser.add_argument("--weather-root", type=Path, default=Path("data/weather/stations"))
    parser.add_argument("--market-root", type=Path, default=Path("data/market"))
    parser.add_argument("--twc", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=Path("data/results/expansion"))
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--reuse-weather", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if len(args.stations) != len(set(args.stations)):
        parser.error("Station arguments must be unique")
    with ThreadPoolExecutor(max_workers=args.workers) as workers:
        results = list(workers.map(lambda station: station_job(station, args), args.stations))
    path = args.output / "run-status.json"
    previous = json.loads(path.read_text()) if args.reuse_weather and path.exists() else []
    status = {record["station"]: record for record in [*previous, *results]}
    path.write_text(json.dumps([status[station] for station in sorted(status)], indent=2) + "\n")
    for result in results:
        print(result["station"], result["status"])
    if any(result["status"] == "error" for result in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
