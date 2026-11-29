# M8 · Domestic contract and market evaluation

The contract pool covers 20 stations and 6,134 paired station-days. The conditional KDE had the lowest pooled log loss and Brier score among the forecast models. Across the identical quote-eligible dates, normalized Kalshi midpoints outperformed all three forecast models.

## Settled partitions

| Weighting | Gaussian log loss / Brier | Pooled KDE log loss / Brier | Conditional KDE log loss / Brier |
| --- | ---: | ---: | ---: |
| Equal station | 1.71446 / 0.81488 | 1.68555 / 0.80691 | 1.66081 / 0.79894 |
| Equal station-day | 1.71191 / 0.81379 | 1.68306 / 0.80581 | 1.65889 / 0.79816 |

The equal-station conditional KDE minus Gaussian difference was −0.05365 [−0.06359, −0.04453] in log loss and −0.01594 [−0.01854, −0.01320] in summed multiclass Brier. The corresponding equal-station-day estimates were −0.05302 [−0.06281, −0.04417] and −0.01563 [−0.01823, −0.01292].

## Paired quote benchmark

The market pool covers 20 stations and 1,673 paired station-days, 27.3% of the model-scored dates at those stations. Boston attempted all 269 held-out events. The other stations attempted a deterministic, evenly spaced sample of up to 96 open-at-cutoff dates. This sampling and the complete-quote rule determine the scope of the pooled market result. [Quote coverage](tables/station-quote-coverage.csv) decomposes the loss stage by stage: of the 4,465 settled events at those stations that did not reach the market cohort, 4,028 were candidate dates the 96-date sample never retrieved, 420 were sampled dates without a complete, admissible quote set, and 17 were not open at the prior-day cutoff.

| Weighting | Gaussian log loss / Brier | Pooled KDE log loss / Brier | Conditional KDE log loss / Brier | Kalshi midpoint log loss / Brier |
| --- | ---: | ---: | ---: | ---: |
| Equal station | 1.75325 / 0.82787 | 1.73021 / 0.82115 | 1.70996 / 0.81406 | 1.32781 / 0.68057 |
| Equal station-day | 1.76791 / 0.83089 | 1.74127 / 0.82453 | 1.71896 / 0.81689 | 1.33837 / 0.68364 |

The equal-station conditional KDE minus market difference was +0.38214 [0.33785, 0.42989] in log loss and +0.13349 [0.11798, 0.14878] in Brier. The equal-station-day differences were +0.38059 [0.33147, 0.43359] and +0.13325 [0.11667, 0.14927]. The intervals resample seven-day calendar blocks jointly across stations over the available dates. Model and market scores use the same winning observations within each comparison. The Kalshi benchmark uses normalized archived YES midpoints from complete, valid quote sets.

Newark, San Diego, Louisville, and Trenton had 67, 74, 65, and 67 valid settled dates, respectively. All four received quote retrieval attempts and descriptive scores. They produced 22, 25, 19, and 22 admissible quote sets and fell below the 90-day contract and 60-day market pooling floors. Their market comparisons have limited coverage.

## Interpretation

There were 18 station-level weather comparisons where the conditional KDE improved on Gaussian with a paired interval below zero. The remaining six, KAUS, KMIA, KPHL, KPHX, KSAT, and KSEA, were inconclusive. Fourteen individual conditional-versus-pooled weather intervals included zero, despite a pooled advantage for the conditional model. In Boston, pooled KDE versus Gaussian Brier was inconclusive. The paired-differences report flags other station-specific intervals that include zero.

Market score differences apply to the observed quote sample. The event rules also changed source during the study. The high-temperature season and changing rules are intertwined in the dated samples, which limits source-effect interpretation. The inventory and monthly coverage reports record the contributing periods and omissions. [Station inventory](tables/station-inventory.csv) · [Contract scores](tables/station-contract-and-market-scores.csv) · [Quote coverage](tables/station-quote-coverage.csv) · [Source-specific scores](tables/station-contract-source-scores.csv) · [Seasonal scores](tables/station-seasonal-scores.csv) · [Paired differences](tables/station-paired-differences.csv) · [Station calibration plots](figures/stations/)
