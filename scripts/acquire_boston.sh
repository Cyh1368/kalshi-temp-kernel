#!/usr/bin/env bash
set -euo pipefail

study_root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$study_root"
study_python=${PYTHON_BIN:-python3}
mkdir -p data/weather data/market data/twc

download() {
  local path=$1
  local url=$2
  if [[ ! -s "$path" ]]; then
    curl -fsSL --retry 3 "$url" -o "$path.download"
    mv "$path.download" "$path"
  fi
}

download data/weather/kbos_gfs_mos_2021-12-31_to_2026-10-30.csv \
  'https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py?station=KBOS&model=GFS&sts=2021-12-31T12%3A00Z&ets=2026-10-30T12%3A00Z&format=csv'
download data/weather/cli_bos_2022-2026.zip \
  'https://mesonet.agron.iastate.edu/cgi-bin/afos/retrieve.py?pil=CLIBOS&fmt=zip&limit=9999&sdate=2022-01-01T00%3A00Z&edate=2026-11-29T00%3A00Z'
download data/market/kxhightbos-current-terms.pdf \
  'https://assets.kalshi.com/contract_terms/GLOBALTEMPERATURE.pdf'

if [[ ! -s data/market/kxhightbos/retrieval_manifest.json ]]; then
  "$study_python" scripts/market.py discover KXHIGHTBOS --start-ts 1640995200 --end-ts 1793577600
fi
if [[ ! -s data/market/kxhightbos/quotes_cutoff_2022-01-01_2026-11-30.json &&
      ! -s data/market/kxhightbos/quotes_cutoff_2026-02-05_2026-10-31.json ]]; then
  "$study_python" scripts/market.py cutoff-quotes KXHIGHTBOS \
    --first-date 2026-02-05 --last-date 2026-10-31 \
    --cutoff-hour 16 --freshness-seconds 3600 --timezone America/New_York
fi

"$study_python" scripts/twc.py curl-config 2026-08-01 2026-11-27 data/twc > data/twc/fetch.curl
if rg -q '^url = ' data/twc/fetch.curl; then
  curl -fsSL --config data/twc/fetch.curl
fi
"$study_python" scripts/twc.py normalize 2026-08-01 2026-11-27 data/twc
