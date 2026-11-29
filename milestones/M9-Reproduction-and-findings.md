# M9 · Reproduction and findings

The full workflow ran for Boston and for every eligible Kalshi daily-high station. The conditional KDE beat the Gaussian baseline on both weather and contract holdout samples, and Kalshi's own pre-cutoff midpoints beat every model on the quote-eligible dates. Every published number was regenerated from archived raw inputs in an independent replay, and the pooled estimates, study tables, and verification logs were rebuilt from the replay directories in this final pass and re-run from a clean checkout.

## Forecast horizon and training target

The weather cohort scores next-day forecasts from the frozen 12 UTC GFS MAV cycle against NWS climatological-report highs. The contract cohort scores those same fits against each event's settled winner, so it includes dates whose event rules named The Weather Company rather than NWS. The cutoff is 16:00 local time on the day before the target date, which puts the median cutoff-to-settlement lead in the 6,134-event contract cohort at 39.11 hours (interquartile range 38.24 to 39.23; range 35.53 to 188.15; 0.33% of events beyond 48 hours). That is 15.1 hours longer than the proposal's 24-hour target, and Boston's audited median was 39.54 hours. [Boston timing audit](M2-Boston-source-and-settlement-audit.md) Per-station medians are in the `median_cutoff_to_settlement_hours_scored_events` column of [contract and market scores](tables/station-contract-and-market-scores.csv).

Splitting the same cohort by the source each event rule named gives the following. Both classes contain all 20 pooled stations, and the equal-station weighting is applied within each class.

| Governing source | Events | Stations | Gaussian | Pooled KDE | Conditional KDE | Conditional − Gaussian | Conditional − pooled |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NWS climatological report | 4,554 | 20 | 1.72890 | 1.69753 | 1.67857 | −0.05032 [−0.06180, −0.04001] | −0.01895 [−0.02582, −0.01155] |
| The Weather Company | 1,580 | 20 | 1.66932 | 1.64758 | 1.60693 | −0.06239 [−0.08093, −0.04451] | −0.04066 [−0.05206, −0.03041] |

Log loss is shown; the matching summed Brier differences are −0.01406 [−0.01684, −0.01120] for NWS dates and −0.02110 [−0.02666, −0.01638] for Weather Company dates. Median lead time was 38.55 hours on NWS-governed dates and 39.19 hours on Weather Company dates. The two classes cover different parts of the season, so these are descriptive splits by rule source, not a source effect: the rule change and the high-temperature season are intertwined. Regenerate the split with `scripts/source_split.py` (written to `data/results/contract-source-split.json`); per-station and per-source scores remain in [source-specific scores](tables/station-contract-source-scores.csv).

## Findings

| Cohort | Sample | Best model | Leading score | Baseline | Paired difference versus Gaussian |
| --- | --- | --- | ---: | ---: | ---: |
| Weather RPS, 24 domestic stations | 8,735 paired station-days, Nov 2025 – Oct 2026 | Conditional KDE | 1.71182 | 1.75686 | −0.04504 [−0.05536, −0.03436] |
| Contract log loss, 20 stations | 6,134 settled station-days | Conditional KDE | 1.66081 | 1.71446 | −0.05365 [−0.06359, −0.04453] |
| Contract log loss on quote-eligible dates, 20 stations | 1,673 paired station-days | Kalshi midpoint | 1.32781 | 1.75325 | −0.42544 [−0.47875, −0.37732] |

The two forecast comparisons in the table exclude zero and favour the conditional KDE over the Gaussian baseline: weather RPS across 24 stations, and settled-contract log loss across 20 stations. The third row is a different comparison and runs the other way: it sets the normalized Kalshi midpoint against the Gaussian baseline on the quote-eligible dates, and the market wins. The conditional model also ranked ahead of the pooled KDE in the pooled weather (−0.03241 [−0.04147, −0.02296]) and contract (−0.02474 [−0.03126, −0.01775]) comparisons. Against the market benchmark the models lose: conditional KDE minus Kalshi midpoint was +0.38214 [0.33785, 0.42989] in log loss and +0.13349 [0.11798, 0.14878] in Brier, so no forecast model beat the archived midpoints on the dates with complete, fresh quotes. Boston alone behaved the same way: holdout RPS fell from 1.9399 to 1.8939, while on the 244 quote-paired events the conditional KDE scored 1.7769 log loss against 1.3838 for the normalized midpoint. See [M4](M4-Boston-weather-holdout.md), [M5](M5-Boston-contract-and-market-holdout.md), [M7](M7-Domestic-weather-evaluation.md), and [M8](M8-Domestic-contract-and-market-evaluation.md).

Comparisons that stayed inconclusive: the six weather stations KAUS, KMIA, KPHL, KPHX, KSAT, and KSEA had conditional-versus-Gaussian intervals containing zero; 14 of the 24 individual conditional-versus-pooled weather intervals contained zero despite the pooled advantage; Boston's pooled-KDE-minus-Gaussian Brier difference was −0.0017 [−0.0064, 0.0031]; and the four short-series stations had market samples too small to interpret. [Station paired differences](tables/station-paired-differences.csv) records every interval.

## Reproduction record

- Boston was built twice from the archived raw inputs. Every JSON and JSONL output in the published and replay runs matches at 1×10⁻¹⁰ absolute tolerance, including run identifiers. The single remaining difference is one receipt field that echoes its own run directory (`input/cli-completed.manifest.json.source_file`), so the final comparison skips `input/`.
- The 23 other domestic stations were fitted and scored independently under `data/results/expansion/` and `data/results/expansion-replay/`. All 23 replay comparisons pass at 1×10⁻¹⁰ with run identifiers included, and all 46 station calibration figures plus both Boston figures are byte-identical to the committed copies.
- `scripts/verify_all.sh` re-ran the timestamp, settlement-partition, quote-freshness, probability-sum, and paired-key audits on 24 published and 24 replay run directories and re-ran all 24 replay comparisons. Every audit reproduced the published counts, for example KATL 1,765 station-day keys, 364 paired weather days, 270 paired contracts, and KBOS 1,765, 364, 269. Logs are in `data/results/final-verification/`.
- The pooled estimates and study tables were regenerated from the replay directories in this pass. `data/results/pooled-final.json` matched the published file to 7.8×10⁻¹¹ and the study tables matched to 2.1×10⁻⁹, largest in the bootstrap interval columns (point estimates within 7.0×10⁻¹⁰). No value changed at the four-decimal precision used in the reports, so the published text stands; the committed table copies were refreshed from the replay run. The residual comes from floating-point summation order: the original runs used a Python 3.12.16 interpreter and this pass rebuilt the same pinned package set on Python 3.12.3.
- **Clean-checkout test.** The test cloned `main` at `91fbcfe` into an empty directory, copied the 2.1 GB frozen bundle to `./data`, created a fresh virtual environment with `scripts/setup-research.sh`, and ran `scripts/verify_all.sh`. It verified all 4,221 bundle files by SHA-256, re-ran 25 audits and 24 replay comparisons at 1×10⁻¹⁰, and finished in 32 seconds. `scripts/study_tables.py` then reproduced all 11 committed tables byte for byte, and `scripts/pool.py` reproduced the pooled estimates exactly (and within 7.8×10⁻¹¹ of the original 3.12.16 build). The transcript is `data/results/final-verification/clean-checkout-test.log`.

## Environment and commands

The pinned package list is [scripts/setup-research.sh](../scripts/setup-research.sh) (numpy 2.5.4, scipy 1.18.1, scikit-learn 1.9.1, matplotlib 3.11.2). The virtual-environment interpreter links `libpython3.12` from the module, so load the module in the same shell as every command. Seeds, splits, floors, and pooling thresholds are fixed in [scripts/design.py](../scripts/design.py) (seed 4710, seven-day bootstrap blocks, 90-day contract and 60-day market floors). Set `OPENBLAS_NUM_THREADS=1` and use at most two national workers on the 1 GiB login host.

```bash
module load Python/3.12.3-GCCcore-13.3.0
bash scripts/setup-research.sh /tmp/kalshi-temp-kernel/research-venv
py=/tmp/kalshi-temp-kernel/research-venv/bin/python
export OPENBLAS_NUM_THREADS=1 PYTHON_BIN=$py
```

Acquisition, run, scoring, and verification, in order:

```bash
# Boston raw inputs: IEM GFS MOS archive, NWS CLI reports, Kalshi events and quotes
PYTHON_BIN=$py bash scripts/acquire_boston.sh
# Domestic stations: MOS archive + NWS CLI labels, then offline rebuild
$py scripts/batch_weather.py --all --labels
$py scripts/batch_weather.py --all --offline
# Alias groups from the saved daily-high catalog snapshot
$py scripts/catalog.py data/market/daily_high_temperature_series.json \
  data/market/daily_high_station_inventory.json
$py scripts/market.py inventory   # and: discover, catalog, quotes, cutoff-quotes
$py scripts/acquire_station_quotes.py
$py scripts/probe_international.py  # frozen-product coverage check for 20 international stations

# Fit and score. Exclude KBOS from the expansion list when pooling with Boston.
OUT_DIR=data/results/boston-published PYTHON_BIN=$py bash scripts/run_boston.sh
$py scripts/run_expansion.py $(ls data/weather/stations | grep -vx KBOS | tr '\n' ' ') \
  --twc data/twc/observations.json --output data/results/expansion-replay --workers 2

# Pool, build the study tables, and split the contract cohort by governing source
$py scripts/pool.py data/results/boston-published/weather/predictions.jsonl \
  data/results/expansion-replay/*/weather/predictions.jsonl \
  --contracts data/results/boston-published/contracts/predictions.jsonl \
  data/results/expansion-replay/*/contracts/predictions.jsonl \
  --output data/results/pooled-final.json
$py scripts/study_tables.py --boston data/results/boston-published \
  --expansion data/results/expansion-replay --output data/results/study-tables
$py scripts/source_split.py data/results/boston-published/contracts/predictions.jsonl \
  data/results/expansion-replay/*/contracts/predictions.jsonl \
  --output data/results/contract-source-split.json

# Audits, replay comparisons, and the input/output manifest
bash scripts/verify_all.sh
$py scripts/national_manifest.py build && $py scripts/national_manifest.py verify
$py scripts/national_manifest.py verify --root /path/to/bundle   # a staged copy

# Stage the frozen bundle for another researcher (needs a writable target)
$py scripts/make_bundle.py --output /path/to/bundle
```

`run_boston.sh` accepts a separate `OUT_DIR` for a replay and `REFERENCE_WEATHER_DIR` / `REFERENCE_CONTRACT_DIR` to score a replay against the published cohort. `verify.py compare` checks any published directory against a replay at a chosen tolerance.

## Receipts and artifacts

`data/results/national-manifest.json` holds one SHA-256 record per file for 4,221 files; [national-manifest.md](national-manifest.md) indexes it by section and lists the 61 retrieval receipts with record counts. The index records the commit whose tree contains the scored scripts, and `scripts/national_manifest.py verify` re-hashes a local copy and reports any mismatch.

| Section | Files | Bytes |
| --- | ---: | ---: |
| `code` (git-tracked scripts) | 28 | 230,300 |
| `raw_weather` (`data/weather/`) | 366 | 1,227,247,358 |
| `raw_market` (`data/market/`) | 2,697 | 474,191,331 |
| `raw_twc` (`data/twc/`) | 121 | 5,621,100 |
| `retrieval_manifests` | 61 | 5,379,795 |
| `boston_run_outputs` | 22 | 13,500,441 |
| `boston_replay_outputs` | 22 | 13,500,609 |
| `domestic_run_outputs` (`expansion-replay/`) | 346 | 196,933,026 |
| `domestic_published_outputs` (`expansion/`) | 472 | 196,861,530 |
| `study_tables` (11 tables, pooled JSON, source split) | 13 | 293,253 |
| `verification_logs` | 73 | 10,063 |

The three raw-input sections total 3,184 files and 1.71 GB; the whole bundle is 4,221 files and 2,133,768,806 bytes.

## Frozen bundle and access

The frozen inputs, run outputs, and logs live outside Git in the study checkout on Bouchet home storage: `/nfs/roberts/home/cpsc4710_ch2499/kalshi-temp-kernel/data` (seen as `/home/cpsc4710_ch2499/kalshi-temp-kernel/data` inside the coding-agent container). That directory is the bundle; the manifest above is its index.

To hand it to another researcher, stage a copy that matches the manifest exactly:

```bash
python scripts/make_bundle.py --output /nfs/roberts/project/cpsc4710/cpsc4710_ch2499/kalshi-temp-kernel-bundle
```

`make_bundle.py` copies precisely the files the manifest lists and writes a `BUNDLE.md` with the commit, counts, and the two commands below. The coding-agent container mounts group storage read-only, so run that copy step from an ordinary Bouchet login node where the group path is writable, or point `--output` at any directory the recipient can read.

The recipient then needs only the repository and the bundle:

```bash
git clone git@github.com:Cyh1368/kalshi-temp-kernel.git checkout && cd checkout
cp -r /path/to/bundle/data ./data
module load Python/3.12.3-GCCcore-13.3.0
bash scripts/setup-research.sh /tmp/research-venv
PYTHON_BIN=/tmp/research-venv/bin/python bash scripts/verify_all.sh
```

Each station keeps `manifest.json` (IEM MOS query URL, cycle, retrieval timestamp, raw SHA-256, row count) and `cli_manifest.json` (NWS climatological-report archive and label selection) under `data/weather/stations/<ICAO>/`; quote retrieval keeps `data/market/cutoff_quote_acquisition_log.jsonl` and `data/market/domestic_series_retrieval_summary.json`. Raw inputs and generated prediction data stay outside Git through `.git/info/exclude`; only scripts, reports, tables, and figures are committed.

## Limits of the eligible samples

- **International stations.** All 20 international daily-high series returned zero 12 UTC maximum-temperature records for the study window from the frozen GFS product. They are excluded from weather, contract, and quote scoring; no substitute product or station was used. [International coverage](tables/international-coverage.csv)
- **Aggregate contracts.** Three catalog series are aggregate or national contracts with no fixed station and are outside the station study. 35 domestic series and aliases map to the 24 scored stations. [Station inventory](tables/station-inventory.csv)
- **Governing-source labels.** No station reached the frozen 365 verified pre-holdout numeric labels taken from the exchange's governing source, so no governing-only model was fitted. Weather scoring uses timestamped NWS climatological-report observations; contract scoring uses each event's verified winner. Where an event rule named a different source, the mismatch is recorded rather than modelled. [Validation splits](tables/station-validation-splits.csv)
- **Market coverage.** The quote benchmark covers 1,673 of the 6,134 contract-scored station-days (27.3%), and the loss is mostly the sampling cap rather than missing quotes. At the 20 pooled stations, 6,138 settled holdout events had 6,121 dates whose bins were all open at the prior-day cutoff; the deterministic sample capped retrieval at 96 dates per station, so 4,028 candidate dates (90.2% of the total loss) were never sampled, and 420 sampled dates had no complete, admissible quote set. Boston, which retrieved its whole holdout window instead of a sample, lost only 25 of 269 events to incomplete quotes. The four short-series stations retrieved every candidate date and lost 185 of 273 (67.8%) to incomplete or inadmissible quotes. The per-station funnel is in [quote coverage](tables/station-quote-coverage.csv); the market conclusion is scoped to the paired sample and is not an estimate of what the unsampled dates would have shown. Archive intervals bound the quote timing but do not carry the original intra-interval timestamps.
- **Short series.** Newark, San Diego, Louisville, and Trenton produced 22, 25, 19, and 22 admissible quote sets on 67, 74, 65, and 67 valid settled dates. They fall below the 90-day contract and 60-day market pooling floors and are reported descriptively.
- **Rule changes.** Event rules changed governing source during the study window, for example Boston on 2026-08-14. Season and rule period are intertwined in the dated samples, which limits any source-effect interpretation. [Source-specific scores](tables/station-contract-source-scores.csv) · [Seasonal scores](tables/station-seasonal-scores.csv)
- **Omitted optional work.** Leave-one-cycle-out validation and simulated profit and loss were optional under the study plan and were not run, so this report makes no trading-cost or strategy claim; it scores probability forecasts against settled outcomes.
