# M3 · Boston analysis datasets

The frozen station-day table contains 1,765 unique Boston dates. The NWS-only meteorological cohort pairs 1,391 forecasts and exact labels in January 2022 through October 2025 and 364 in the November 2025 through October 2026 holdout. The pre-holdout exclusions are eight days without a completed numeric CLI report and May 30, 2025 without a prior-day 12 UTC forecast. An older issuance existed for May 30 and was excluded. The holdout lost one date with no completed exact CLI label.

The CLI parser retains archived publication versions, recognizes the record-setting `R` suffix on integer temperatures, and handles signed values. The NWS meteorological file selects the latest numeric version issued at or after the full climate reporting day ended. It records the selected report’s real publication time. The governing-source file verifies the exchange’s common numeric expiration value against the source record and the winning bin. It has 190 verified NWS highs and 78 Weather Company highs. All 268 fall in the final holdout. The Boston public market series has no pre-holdout governing labels, so the governing-only model comparison has no eligible training cohort. Contract scoring uses the models trained on the separately labeled NWS meteorology data.

The same-issue candidate predictors are available on all 1,764 valid forecast dates. Cloud cover is the mean published ordinal category over the daytime proxy window, using scores 0, 0.125, 0.375, 0.75, and 1 for clear, few, scattered, broken, and overcast. Dew point is the mean instantaneous forecast in °F over the same window. Both require at least three valid values. Precipitation probability uses the 12-hour forecast interval whose midpoint falls inside that window, in percent. Out-of-range, missing, or unsupported archive codes stay missing until fold-local imputation. All predictors were derived from the same 12 UTC issuance and inherit its availability timestamp. [IEM forecast-download fields](https://mesonet.agron.iastate.edu/mos/fe.phtml) · [NOAA MOS bulletin](https://www.weather.gov/media/mdl/mdltpb05-03.pdf)

## Dataset fields

| Grain | Key | Important fields and checks |
| --- | --- | --- |
| Station rule | Station, series, effectivity | Physical station, forecast ID, CLI ID, timezone, governing source, rule dates and raw metadata reference. |
| Station day | Station, target date | UTC cutoff, issue and availability times, separate forecast and observation windows, exact high, source, publication, and exclusions. |
| Event bin | Market ticker within event | Original floor and cap, normalized inclusive integer labels, open, close and actual settlement timestamps, payout, final result, and underlying expiration value. |
| Quote | Ticker and interval end | Archived YES bid and ask closes, source, interval start and end, maximum age, per-bin and whole-event eligibility. |
| Evaluation | Station date or event-bin, cohort and model | Paired probabilities, observation, model settings, split dates, scores, and conditional KDE effective neighbor count. |

Checks confirmed every included MOS issue occurred the previous day, every availability time preceded the cutoff, every forecast window lay within the appropriate fixed-standard-time reporting day, and every selected meteorological label arrived after the completed reporting interval. Observations and market results were joined using Boston target dates. The event file retains the 269 settled outcomes even if any quote is missing. Tests using strict tail rules and inclusive interior rules assigned exactly one bin at each tested integer and recovered total predictive mass of one within 10⁻¹².

The initial August–October quote archive sample had 74 complete eligible sets under the 60-minute maximum age rule. Each accepted quote interval began at or before the cutoff and its entire duration lay in the freshness window. The full holdout quote pass is a separate acquisition run.
