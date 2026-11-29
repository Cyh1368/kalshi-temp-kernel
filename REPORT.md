# Learning Temperature Forecast Uncertainty with Kernel Methods

Daniel Guo, Cheng-You Ho, and Brent Hu

## Abstract

We tested whether kernel density estimation improves next-day temperature probabilities and how those probabilities compare with Kalshi prices. We began with Boston Logan and fitted separate models for 24 domestic stations using archived GFS Model Output Statistics forecasts and National Weather Service daily highs. On 8,735 held-out station-days, conditional kernel density estimation reduced the equal-station mean ranked probability score from 1.7569 to 1.7118, a 2.6% improvement over a Gaussian forecast-error model. It also had the lowest log loss of the three forecast models on 6,134 settled contract station-days. On the 1,673 station-days with eligible quotes, normalized Kalshi midpoints scored 1.3278 in log loss compared with 1.7100 for conditional KDE. The study used a 16:00 local cutoff on the day before the target date, a median 39.11 hours before contract settlement. Profitability remains untested.

## Introduction

A point forecast of 72 °F does not tell us how likely the reported daily high is to fall in Kalshi's 71 to 72 °F bin. A one-degree error can change which contract pays out, and the relevant high depends on the station and reporting rules named in the contract. We estimated a distribution around each forecast so we could assign probabilities to every bin, including the open-ended tails.

We asked whether a flexible estimate of past forecast errors improves those probabilities, whether conditioning on forecast characteristics adds further accuracy, and how the resulting probabilities score against prices observed at the same cutoff. Boston Logan was the pilot. The station inventory identified 44 physical stations, of which 24 domestic stations supported the weather evaluation. Three aggregate series had no fixed station. [Research spec](RESEARCH_SPEC.md) · [Station inventory](milestones/M6-Station-inventory-and-pilot.md)

## Data and methods

We used the prior day's 12 UTC GFS MAV forecast from the Iowa Environmental Mesonet archive. The forecast high describes the 07:00 to 19:00 local standard time window and serves as a predictor for the full-day high. We paired it with the National Weather Service (NWS) completed daily climate report. When an actual forecast issuance timestamp was unavailable, we allowed five hours after initialization before treating the product as available. Forecasts and predictors had to be available by 16:00 local time on the day before the target date. [Boston study design](milestones/M1-Boston-study-design.md) · [Dataset checks](milestones/M3-Boston-analysis-datasets.md)

For each station, we modeled the residual `e = T - F`, where `T` is the reported high and `F` is the forecast high. The Gaussian baseline estimated the mean and standard deviation of the training residuals. The pooled KDE fitted a Gaussian kernel to each residual and gave all kernels equal weight. The conditional KDE gave more weight to historical days with similar standardized predictors. We screened predictors with LASSO and kept the annual sine and cosine together whenever either was selected. In Boston, the final conditional model retained the forecast high, both seasonal terms, precipitation probability, and dew point. [Boston tuning results](milestones/M4-Boston-weather-holdout.md)

We tuned the models with expanding chronological validation blocks. Each fit used labels available by the first prediction cutoff for that block. We fixed the settings before evaluating the November 2025 through October 2026 holdout. To score a contract, we shifted the fitted residual distribution by the forecast high and integrated between the bin boundaries. With integer-reported highs, the 71 to 72 °F bin receives the mass from 70.5 up to 72.5 °F. We verified each event's partition and used its settled winner for contract scoring. No station had the required 365 verified numeric settlement labels before the holdout, so all contract predictions came from the NWS-trained fits. [Validation splits](milestones/tables/station-validation-splits.csv) · [Settlement audit](milestones/M2-Boston-source-and-settlement-audit.md)

We scored the weather distributions with ranked probability score (RPS) and the contract probabilities with multiclass log loss and summed Brier score. Lower scores are better. For the market benchmark, we took the midpoint of the archived YES bid and ask for each bin and normalized the midpoints to sum to one. An event needed a complete set of valid two-sided quotes from intervals ending by the cutoff and lying wholly within the preceding hour. We scored the models and the market on the same eligible events. Pooled confidence intervals use paired seven-day calendar blocks, resampling the same dates across stations. [Market evaluation](milestones/M8-Domestic-contract-and-market-evaluation.md)

## Results

### Boston pilot

| Model | Weather RPS (364 days) | Contract log loss (269 events) | Paired log loss (244 events) | Paired Brier (244 events) |
| --- | ---: | ---: | ---: | ---: |
| Gaussian | 1.9399 | 1.8445 | 1.8655 | 0.8510 |
| Pooled KDE | 1.9301 | 1.7965 | 1.8124 | 0.8497 |
| Conditional KDE | 1.8939 | 1.7643 | 1.7769 | 0.8384 |
| Kalshi midpoint | N/A | N/A | 1.3838 | 0.6909 |

The conditional model improved on Gaussian by 0.0459 RPS points (95% CI for conditional minus Gaussian [−0.0778, −0.0146]). Its central 80% prediction interval covered 81.9% of observed highs and averaged 8.37 °F wide. On the quote-paired events, conditional KDE had 0.3931 higher log loss than the market (95% CI [0.2718, 0.5262]). [Boston weather holdout](milestones/M4-Boston-weather-holdout.md) · [Boston contract holdout](milestones/M5-Boston-contract-and-market-holdout.md) · [Weather calibration](milestones/figures/KBOS-threshold-calibration.svg) · [Contract calibration](milestones/figures/KBOS-contract-calibration.svg)

### Domestic holdout

The table gives each included station equal weight. Weighting each station-day equally gave the same rankings.

| Cohort and metric | Stations | Station-days | Gaussian | Pooled KDE | Conditional KDE | Kalshi midpoint |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Weather RPS | 24 | 8,735 | 1.75686 | 1.74423 | 1.71182 | N/A |
| Settled contract log loss | 20 | 6,134 | 1.71446 | 1.68555 | 1.66081 | N/A |
| Settled contract Brier | 20 | 6,134 | 0.81488 | 0.80691 | 0.79894 | N/A |
| Quote-paired log loss | 20 | 1,673 | 1.75325 | 1.73021 | 1.70996 | 1.32781 |
| Quote-paired Brier | 20 | 1,673 | 0.82787 | 0.82115 | 0.81406 | 0.68057 |

Relative to Gaussian, conditional KDE lowered weather RPS by 0.04504 (95% CI for conditional minus Gaussian [−0.05536, −0.03436]) and settled-contract log loss by 0.05365 (95% CI [−0.06359, −0.04453]). It improved on the pooled KDE by 0.03241 RPS points (95% CI for conditional minus pooled [−0.04147, −0.02296]) and by 0.02474 in settled-contract log loss (95% CI [−0.03126, −0.01775]). Conditional KDE beat Gaussian on weather RPS at 18 stations with paired intervals below zero. The other six comparisons were inconclusive. On quote-paired dates, conditional KDE had 0.38214 higher log loss (95% CI [0.33785, 0.42989]) and 0.13349 higher Brier score (95% CI [0.11798, 0.14878]) than the market. [Domestic weather results](milestones/M7-Domestic-weather-evaluation.md) · [Domestic contract and market results](milestones/M8-Domestic-contract-and-market-evaluation.md) · [Paired comparisons](milestones/tables/station-paired-differences.csv)

| Governing source | Events | Gaussian log loss | Conditional KDE log loss | Conditional minus Gaussian (95% CI) |
| --- | ---: | ---: | ---: | ---: |
| NWS climatological report | 4,554 | 1.72890 | 1.67857 | −0.05032 [−0.06180, −0.04001] |
| The Weather Company | 1,580 | 1.66932 | 1.60693 | −0.06239 [−0.08093, −0.04451] |

Both source groups include all 20 pooled stations. The contract cohort's median cutoff-to-settlement time was 39.11 hours, with the middle half between 38.24 and 39.23 hours. Boston's median was 39.54 hours. [Source and lead-time results](milestones/M9-Reproduction-and-findings.md#forecast-horizon-and-training-target)

## Discussion

Conditioning the error distribution on forecast characteristics gave a modest improvement over Gaussian errors and over the pooled KDE. The improvement carried over to contract probabilities, including dates governed by The Weather Company. The sources covered different parts of the year, so the source split cannot isolate the effect of changing the settlement provider. The pooled improvement also masks variation across stations. Fourteen of the 24 individual weather comparisons between conditional and pooled KDE had confidence intervals that included zero. [Domestic weather results](milestones/M7-Domestic-weather-evaluation.md) · [Source-specific scores](milestones/tables/station-contract-source-scores.csv)

The market comparison covers 27.3% of contract-scored station-days. The retrieval cap of 96 dates per expansion station left 4,028 candidate dates unsampled. Another 420 sampled dates lacked a complete set of admissible quotes. Boston attempted the full window and retained 244 of 269 events. A profitable trading rule could still depend on a subset of contracts and the prices available to trade. We did not simulate orders, fills, or fees, so the study provides no estimate of profit, loss, or return. [Quote coverage](milestones/tables/station-quote-coverage.csv) · [Boston market scores](milestones/M5-Boston-contract-and-market-holdout.md)

The proposal asked about probabilities 24 hours before settlement. The fixed prior-day cutoff was roughly 15 hours earlier than that target in the median event, so these results apply to the earlier information set. Coverage also remains domestic. The chosen forecast product and cycle returned no maximum-temperature records for the 20 international stations during the study window. Extending the study to those stations would require an archived forecast source with a verifiable issue time and a station mapping that matches the settlement rules. [Reproduction and study limits](milestones/M9-Reproduction-and-findings.md) · [International coverage](milestones/tables/international-coverage.csv)

The repository contains the analysis scripts, station tables, and calibration figures. The researcher's clean-checkout test used the frozen bundle to verify 4,221 files by SHA-256, rerun the audits and replay comparisons, and regenerate the pooled estimates and committed tables. The manifest and bundle access instructions describe what a second researcher needs to repeat those checks. [Reproduction record and bundle instructions](milestones/M9-Reproduction-and-findings.md#frozen-bundle-and-access) · [Manifest index](milestones/national-manifest.md)

## References

- Guo, D., Ho, C.-Y., and Hu, B. *Learning Temperature Forecast Uncertainty with Kernel Methods*. Course project proposal.
- Iowa Environmental Mesonet. [Archived Model Output Statistics](https://mesonet.agron.iastate.edu/mos/) and [NWS text product archive](https://mesonet.agron.iastate.edu/wx/afos/).
- NOAA National Weather Service. [GFS MOS technical bulletin](https://www.weather.gov/media/mdl/mdltpb05-03.pdf) and [Boston climate product descriptions](https://www.weather.gov/box/product_descriptions).
- Kalshi. [Global temperature contract terms](https://assets.kalshi.com/contract_terms/GLOBALTEMPERATURE.pdf) and [historical market candlestick documentation](https://docs.kalshi.com/api-reference/historical/get-historical-market-candlesticks).
- The Weather Company. [Climate reports for Kalshi](https://weather.com/kalshi).
- Project records. [Study design](milestones/M1-Boston-study-design.md), [domestic weather evaluation](milestones/M7-Domestic-weather-evaluation.md), [domestic contract and market evaluation](milestones/M8-Domestic-contract-and-market-evaluation.md), and [reproduction and findings](milestones/M9-Reproduction-and-findings.md).
