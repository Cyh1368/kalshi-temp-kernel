#!/usr/bin/env bash
# Re-run the reproduction audits and replay comparisons for every published run.
#
# Usage: PYTHON_BIN=/path/to/python scripts/verify_all.sh [log_directory]
#
# The log directory defaults to data/results/final-verification. Each station gets
# an audit log for the published and replay directories plus a comparison log, so a
# reviewer can confirm the published counts and the 1e-10 replay tolerance.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
py=${PYTHON_BIN:-python3}
log_dir=${1:-data/results/final-verification}
mkdir -p "$log_dir"
# Confirm the bundle is intact before re-running anything, so a mismatch is not confused
# with a freshly rewritten log file.
"$py" scripts/national_manifest.py verify

audit() { # audit <station> <tag> <run directory> <station-day file>
  local station=$1 tag=$2 dir=$3 days=$4
  "$py" scripts/audit_outputs.py \
    "$dir/$days" \
    --events "$dir/events.jsonl" \
    --weather-predictions "$dir/weather/predictions.jsonl" \
    --contract-predictions "$dir/contracts/predictions.jsonl" \
    > "$log_dir/${tag}-${station}-audit.log"
}

boston_audit() { # boston_audit <tag> <run directory>
  local tag=$1 dir=$2
  "$py" scripts/audit_outputs.py \
    "$dir/weather/station-days.jsonl" \
    --events "$dir/events.jsonl" \
    --weather-predictions "$dir/weather/predictions.jsonl" \
    --contract-predictions "$dir/contracts/predictions.jsonl" \
    > "$log_dir/${tag}-KBOS-audit.log"
}

for dir in data/results/expansion/*/; do
  station=$(basename "$dir")
  audit "$station" published "data/results/expansion/$station" station_days_with_features.jsonl
  audit "$station" replay "data/results/expansion-replay/$station" station_days_with_features.jsonl
  "$py" scripts/verify.py compare "data/results/expansion/$station" \
    "data/results/expansion-replay/$station" --atol 1e-10 \
    > "$log_dir/replay-$station-compare.log"
done

boston_audit published data/results/boston-published
boston_audit replay data/results/boston-published-replay
"$py" scripts/verify.py compare data/results/boston-published \
  data/results/boston-published-replay --atol 1e-10 --ignore-path input/ \
  > "$log_dir/replay-KBOS-compare.log"

stations=$(find data/results/expansion -mindepth 1 -maxdepth 1 -type d | wc -l)
echo "Audited $((stations + 2)) run directories and compared $((stations + 1)) replays"
