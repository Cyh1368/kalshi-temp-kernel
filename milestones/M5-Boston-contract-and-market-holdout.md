# M5 · Boston contract and market holdout

The full Boston archive supplied 269 held-out settled daily events. The conditional KDE had the lowest model log loss and Brier score. Kalshi’s normalized pre-cutoff midpoints performed better than all three forecast models on the 244 dates with complete eligible quotes. The benchmark retained 90.7% of the model-scored events.

| Model | Settled events | Log loss | Brier | Quote-paired events | Paired log loss | Paired Brier |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Gaussian | 269 | 1.8445 | 0.8487 | 244 | 1.8655 | 0.8510 |
| Pooled KDE | 269 | 1.7965 | 0.8470 | 244 | 1.8124 | 0.8497 |
| Conditional KDE | 269 | 1.7643 | 0.8358 | 244 | 1.7769 | 0.8384 |
| Normalized Kalshi midpoint | — | — | — | 244 | 1.3838 | 0.6909 |

The conditional KDE minus Gaussian log-loss difference was −0.0802, with a paired 95% interval of [−0.1459, −0.0293]. The corresponding Brier difference was −0.0129 [−0.0217, −0.0042]. The pooled KDE minus Gaussian Brier difference was −0.0017 [−0.0064, 0.0031], an inconclusive comparison. The conditional KDE minus market differences were +0.3931 [0.2718, 0.5262] in log loss and +0.1475 [0.1063, 0.1915] in Brier. These are paired circular seven-calendar-day block intervals using 2,000 draws. [Contract calibration plot](figures/KBOS-contract-calibration.svg)

The archive had 244 complete quote sets and 25 incomplete sets in the study window. It covers the 16:00 prior-day cutoff and retains the final YES bid and ask observations from hour-long periods. An accepted interval ended by the cutoff and began at most 60 minutes before it. The median raw midpoint sum was 1.005 (range 0.895–1.125). The median YES spread was 1¢ and the mean was 1.67¢. The spread ranged from 1¢ to 12¢. Archive intervals give a timing bound for the bid and ask closes. Original quote timestamps within the intervals were unavailable. [Kalshi historical candlestick endpoint](https://docs.kalshi.com/api-reference/historical/get-historical-market-candlesticks)

| Settlement source | Contract dates | Quote-paired dates | Gaussian log loss | Pooled KDE log loss | Conditional KDE log loss |
| --- | ---: | ---: | ---: | ---: | ---: |
| NWS Boston Daily Climate Report | 190 | 181 | 1.9172 | 1.8570 | 1.8152 |
| The Weather Company | 79 | 63 | 1.6696 | 1.6510 | 1.6419 |

The NWS-trained models also transferred to the 78 exact Weather Company settlement labels with the following mean RPS values in model order: 1.6730, 1.6545, and 1.6179. On 190 exact NWS settlement labels the corresponding scores were 2.2054, 2.2038, and 2.1532. These two source subsets cover different times of year. The source change therefore cannot identify its own effect on forecast performance. The Boston series lacks governing labels before the holdout, so the study establishes the NWS-trained comparisons and transfer results. October 24 contributes a settled contract winner only.

The matched quote counts were 22 in February, 31 in March, 30 in April, 31 in May, 27 in June, 29 in July, 24 in August, 22 in September, and 28 in October. The model-only season counts were 24 winter, 92 spring, 92 summer, and 61 autumn events.
