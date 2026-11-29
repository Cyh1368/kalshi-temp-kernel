# M6 · Station inventory and pilot

The November 28–29, 2026 Kalshi catalog snapshot contained 547 climate-and-weather series. The daily-high inventory includes 58 series and aliases. The 35 domestic series and aliases map to 24 physical stations. Twenty international series map to one physical station each. Three aggregate or national series lack a single fixed station and are outside the station study. Aliases with no events on their own API listings remain in the inventory because historic event tickers can appear under a successor series. [Kalshi series list API](https://docs.kalshi.com/api-reference/market/get-series-list)

The workflow queried IEM’s full study-date window for each international station using the frozen GFS product. All 20 returned valid CSV headers and zero 12 UTC maximum-temperature records. Each is excluded from weather, contract and quote scoring under the frozen forecast protocol. No alternate station or product was substituted. [IEM MOS archive](https://mesonet.agron.iastate.edu/mos/)

## Pilot validation

Los Angeles and Phoenix test different civil-time conventions. At 16:00 local, the Los Angeles cutoff is 23:00 UTC in daylight-saving time and 00:00 UTC on the following civil-calendar date during standard time. Phoenix is 23:00 UTC year-round. Both retain the original MOS display timestamp and calculate the true 07:00–19:00 local-standard-time forecast proxy separately. The reporting interval remains the full 24-hour local-standard day.

| Pilot station | Valid prior-day forecasts | Paired final-weather days in pilot snapshot | Eligible holdout contracts | Checks |
| --- | ---: | ---: | ---: | --- |
| KLAX, Los Angeles International | 1,764 | 364 | 365 | DST variation, legacy NWS Fahrenheit rules, strict tails and inclusive bins |
| KPHX, Phoenix Sky Harbor | 1,764 | 363 | 270 | Fixed civil UTC offset, held-out NWS to TWC rule change |

The Los Angeles pilot exposed legacy NWS rules that omit the word Fahrenheit and some older API records that omit structured strike values. Values are inherited from the referenced domestic Fahrenheit NWS daily climate report. Where structured strike values are absent, the parser requires the explicit numeric temperature condition in the rule text. It still checks the complete partition and single settled winner. The pilot also caught the threshold-to-outcome alignment in the calibration figure. The corrected figure uses the CDF at each threshold −50 through 125 °F, and Boston’s reported RPS is unchanged at the displayed precision.

Weather eligibility requires at least 365 pre-holdout paired dates available by the first holdout cutoff and 270 paired holdout dates. Contract pooling requires at least 90 valid holdout dates and market pooling at least 60 complete quote dates. Coverage below the pooling thresholds is reported as descriptive. Boston attempts every available event. Expansion quote acquisition samples up to 96 evenly spaced eligible target dates per station, chosen without model outcomes. This limits the rate-limited historical requests. Every sampled date still needs all open bins and fresh two-sided quotes.

## Boston replay

Two independent Boston runs using raw MOS CSV, raw CLI ZIP, archived exchange metadata and candle snapshots, and The Weather Company inputs reproduced counts and scores to 10⁻¹⁰ absolute tolerance. Rebuilt event and governing-label JSONL were byte-identical. The replay used Python 3.12.16 with the pinned environment, and reproduced 1,390 training dates, 364 meteorological holdout dates, 269 eligible contract events, and 244 quote-paired events. [Boston monthly coverage](tables/KBOS-month-coverage.csv) · [Boston runner](../scripts/run_boston.sh)
