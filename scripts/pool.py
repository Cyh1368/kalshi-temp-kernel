"""Pool paired weather-score differences across stations with date-block intervals."""

import argparse
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from design import BOOTSTRAP_BLOCK_DAYS, MIN_CONTRACT_DAYS, MIN_MARKET_DAYS, SEED

MODELS = ("gaussian", "pooled_kde", "conditional_kde")


def calculate(scores, block_length=BOOTSTRAP_BLOCK_DAYS, seed=SEED, n_boot=2000,
              models=MODELS, metric="rps"):
    stations = sorted({s for s, _ in scores})
    if not stations:
        return {"station_n": 0, "station_day_n": 0}
    dated = {date.fromisoformat(d) for _, d in scores}
    start, end = min(dated), max(dated)
    calendar = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    date_index = {d: i for i, d in enumerate(calendar)}
    station_index = {s: i for i, s in enumerate(stations)}
    cube = np.full((len(calendar), len(stations), len(models)), np.nan)
    for (station, day), predictions in scores.items():
        if set(predictions) != set(models):
            raise ValueError(f"Unpaired predictions for {station} {day}")
        cube[date_index[day], station_index[station]] = [predictions[m] for m in models]
    with np.errstate(invalid="ignore", divide="ignore"):
        counts = np.isfinite(cube[:, :, 0]).sum(axis=0)
        values = np.nansum(cube, axis=0)
        point = np.stack([(values / counts[:, None]).mean(axis=0),
                          values.sum(axis=0) / counts.sum()])
    draws = np.zeros((n_boot, 2, len(models)))
    rng = np.random.default_rng(seed)
    offsets = np.arange(block_length)
    for i in range(n_boot):
        starts = rng.integers(0, len(calendar), int(np.ceil(len(calendar) / block_length)))
        sampled = ((starts[:, None] + offsets) % len(calendar)).ravel()[:len(calendar)]
        weight = np.bincount(sampled, minlength=len(calendar))
        n = weight @ np.isfinite(cube[:, :, 0])
        total = np.einsum("i,ijk->jk", weight, np.nan_to_num(cube))
        mask = n > 0
        if not mask.any():
            draws[i] = np.nan
            continue
        draws[i, 0] = (total[mask] / n[mask, None]).mean(axis=0)
        draws[i, 1] = total.sum(axis=0) / n.sum()
    report = {}
    for i, name in enumerate(("equal_station_weight", "equal_station_day_weight")):
        report[name] = {f"mean_{metric}": dict(zip(models, point[i].tolist())), "paired": {}}
        pairs = [(1, 0), (2, 0), (2, 1)]
        if "market" in models:
            pairs.extend((model, models.index("market")) for model in range(3))
        for a, b in pairs:
            diff = draws[:, i, a] - draws[:, i, b]
            report[name]["paired"][f"{models[a]}_minus_{models[b]}"] = {
                "difference": float(point[i, a] - point[i, b]),
                "ci95": np.nanquantile(diff, [0.025, 0.975]).tolist(),
            }
    return {"station_n": len(stations), "station_day_n": len(scores),
            "start": start.isoformat(), "end": end.isoformat(),
            "bootstrap": {"n": n_boot, "block_days": block_length, "seed": seed},
            "stations": dict(zip(stations, counts.tolist())), **report}


def contract_pools(paths):
    events = []
    keys = set()
    for path in paths:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            event = row["event_ticker"]
            if event in keys:
                raise ValueError(f"Duplicate event {event}")
            keys.add(event)
            events.append(row)
    result = {}
    for name, models, minimum in (
        ("contract", MODELS, MIN_CONTRACT_DAYS),
        ("market_paired", (*MODELS, "market"), MIN_MARKET_DAYS),
    ):
        rows = [row for row in events if all("probabilities" in row.get(m, {}) for m in models)]
        days = defaultdict(set)
        for row in rows:
            days[row["station_id"]].add(row["target_date"])
        result[name] = {}
        for metric in ("log_loss", "brier"):
            per_day = defaultdict(lambda: defaultdict(list))
            for row in rows:
                station, day = row["station_id"], row["target_date"]
                if len(days[station]) >= minimum:
                    for m in models:
                        per_day[(station, day)][m].append(row[m][metric])
            result[name][metric] = calculate(
                {key: {m: float(np.mean(values)) for m, values in row.items()}
                 for key, row in per_day.items()}, models=models, metric=metric,
            )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", nargs="*", type=Path)
    parser.add_argument("--contracts", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    scores = defaultdict(dict)
    for path in args.predictions:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            key = (row["station_id"], row["target_date"])
            if row["model"] in scores[key]:
                raise ValueError(f"Duplicate prediction {key} {row['model']}")
            scores[key][row["model"]] = row["rps"]
    result = {"weather": calculate(scores)}
    if args.contracts:
        result.update(contract_pools(args.contracts))
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
