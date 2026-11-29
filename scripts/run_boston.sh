#!/usr/bin/env bash
set -euo pipefail

# Rebuild the Boston weather, settlement, market, and scoring artifacts.
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"
DATA_DIR=${DATA_DIR:-/tmp/kalshi-temp-kernel}
OUT_DIR=${OUT_DIR:-data/results/boston}
if [[ -z "${PYTHON_BIN:-}" ]]; then
  if [[ -x .research-venv/bin/python ]]; then
    PYTHON_BIN="$ROOT/.research-venv/bin/python"
  elif [[ -x "$DATA_DIR/research-venv/bin/python" ]]; then
    PYTHON_BIN="$DATA_DIR/research-venv/bin/python"
  else
    PYTHON_BIN="${HOME}/.conda/envs/graphlm/bin/python"
  fi
fi
export PYTHONPATH="${PYTHONPATH:+$PYTHONPATH:}$ROOT/scripts:$DATA_DIR/deps"
export OPENBLAS_NUM_THREADS=${OPENBLAS_NUM_THREADS:-1}
mkdir -p "$OUT_DIR/input" "$OUT_DIR/weather" "$OUT_DIR/contracts"
{
  printf 'Run command: OUT_DIR=%q PYTHON_BIN=%q scripts/run_boston.sh\n' "$OUT_DIR" "$PYTHON_BIN"
  printf 'Python: %s\n' "$($PYTHON_BIN --version 2>&1)"
  printf 'Pinned environment setup: bash scripts/setup-research.sh .research-venv (requires Python 3.12)\n'
  printf 'Study dates: 2022-01-01 through 2026-10-31; holdout: 2025-11-01 through 2026-10-31\n'
  printf 'Seed: 4710; manifest tolerance: 1e-10 absolute\n'
} > "$OUT_DIR/run-command.txt"

RAW_MOS=data/weather/kbos_gfs_mos_2021-12-31_to_2026-10-30.csv
CLI_ZIP=data/weather/cli_bos_2022-2026.zip
WEATHER="$OUT_DIR/weather/station-days.jsonl"
EVENTS="$OUT_DIR/events.jsonl"
GOVERNED="$OUT_DIR/governing-station-days.jsonl"
CONFIG="$OUT_DIR/input/boston-config.json"

for path in "$RAW_MOS" "$CLI_ZIP" data/weather/boston_weather_config.json \
  data/market/kxhightbos/raw_events.json data/market/kxhightbos/raw_markets_live.json \
  data/market/kxhightbos/raw_markets_historical.json "$DATA_DIR/twc/observations.json"; do
  [[ -e "$path" ]] || { echo "Missing required input: $path" >&2; exit 2; }
done
[[ -x "$PYTHON_BIN" ]] || { echo "Python 3.12 environment not found: $PYTHON_BIN" >&2; exit 2; }

# Normalize the immutable MOS archive, parse all archived CLI versions, and
# select the latest completed CLI report for each target date.
"$PYTHON_BIN" -c 'import json; from stations import domestic_settings; print(json.dumps(domestic_settings({"icao":"KBOS","cliId":"BOS","timezone":"America/New_York"}), indent=2))' > "$CONFIG"
"$PYTHON_BIN" scripts/weather.py normalize-mos-csv --input "$RAW_MOS" \
  --station KBOS --model GFS --timezone America/New_York --lag-hours 5 \
  --cycle-utc 12 --out "$OUT_DIR/input/kbos-mos-daytime-max.jsonl"
"$PYTHON_BIN" scripts/weather.py parse-cli-zip --input "$CLI_ZIP" \
  --start 2022-01-01 --end 2026-10-31 --out "$OUT_DIR/input/cli-versions.jsonl"
"$PYTHON_BIN" scripts/weather.py select-cli-completed \
  --input "$OUT_DIR/input/cli-versions.jsonl" --out "$OUT_DIR/input/cli-completed.jsonl"
"$PYTHON_BIN" scripts/weather.py station-days \
  --config "$CONFIG" \
  --forecasts "$OUT_DIR/input/kbos-mos-daytime-max.jsonl" \
  --outcomes "$OUT_DIR/input/cli-completed.jsonl" \
  --start 2022-01-01 --end 2026-10-31 --out "$OUT_DIR/input/station-days-base.jsonl"
"$PYTHON_BIN" scripts/features.py "$OUT_DIR/input/station-days-base.jsonl" \
  "$RAW_MOS" "$WEATHER"

# Rebuild event bins and cutoff quotes from the archived Kalshi metadata, then
# verify the event-specific settlement source against archived TWC observations.
"$PYTHON_BIN" scripts/contracts.py data/market/kxhightbos --weather "$WEATHER" \
  --output "$EVENTS" --station KBOS
"$PYTHON_BIN" scripts/settlement.py "$WEATHER" "$EVENTS" \
  "$DATA_DIR/twc/observations.json" "$GOVERNED"

"$PYTHON_BIN" scripts/evaluate.py "$WEATHER" --output-dir "$OUT_DIR/weather" \
  --holdout-start 2025-11-01 --holdout-end 2026-10-31 --seed 4710
"$PYTHON_BIN" scripts/score_contracts.py "$WEATHER" "$EVENTS" \
  "$OUT_DIR/weather/summary.json" --verified-labels "$GOVERNED" \
  --output-dir "$OUT_DIR/contracts" --holdout-start 2025-11-01 \
  --holdout-end 2026-10-31 --seed 4710
"$PYTHON_BIN" scripts/coverage.py --weather "$WEATHER" --events "$EVENTS" \
  --governing "$GOVERNED" \
  --output "$OUT_DIR/month-coverage.csv" --start 2022-01-01 --end 2026-10-31

# Optional reference comparison. Older captures can differ after a declared
# scoring correction, so the reference must be supplied explicitly.
if [[ -n "${REFERENCE_WEATHER_DIR:-}" ]]; then
  "$PYTHON_BIN" scripts/verify.py compare "$REFERENCE_WEATHER_DIR" \
    "$OUT_DIR/weather" --atol 1e-10
fi
if [[ -n "${REFERENCE_CONTRACT_DIR:-}" ]]; then
  "$PYTHON_BIN" scripts/verify.py compare "$REFERENCE_CONTRACT_DIR" \
    "$OUT_DIR/contracts" --atol 1e-10
fi

mapfile -d '' INPUT_FILES < <(find data/market/kxhightbos "$DATA_DIR/twc" \
  -type f -print0 | sort -z)
"$PYTHON_BIN" scripts/verify.py manifest \
  scripts/run_boston.sh scripts/coverage.py scripts/design.py scripts/evaluate.py \
  scripts/features.py scripts/models.py scripts/score_contracts.py \
  scripts/settlement.py scripts/weather.py scripts/contracts.py scripts/verify.py \
  "$CONFIG" "$RAW_MOS" "$CLI_ZIP" \
  "$DATA_DIR/twc/observations.json" "${INPUT_FILES[@]}" \
  > "$OUT_DIR/manifest-inputs.md"
find "$OUT_DIR" -type f ! -name 'manifest-outputs.md' -print0 | sort -z | \
  xargs -0 "$PYTHON_BIN" scripts/verify.py manifest > "$OUT_DIR/manifest-outputs.md"
echo "Boston scoring run complete: $OUT_DIR"
