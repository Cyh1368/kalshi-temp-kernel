# M7 · Domestic weather evaluation

The frozen NWS meteorological workflow scored all 24 eligible domestic stations on 8,735 paired holdout station-days. The holdout covered November 2025 through October 2026. Each station contributed 360 to 365 days and used its own fit. The equal-station estimate put conditional KDE first, with a 2.6% mean RPS reduction relative to Gaussian.

| Weighting | Gaussian RPS | Pooled KDE RPS | Conditional KDE RPS |
| --- | ---: | ---: | ---: |
| Equal station | 1.75686 | 1.74423 | 1.71182 |
| Equal station-day | 1.75684 | 1.74420 | 1.71176 |

| Paired RPS difference | Equal station, 95% interval | Equal station-day, 95% interval |
| --- | ---: | ---: |
| Pooled KDE − Gaussian | −0.01263 [−0.01539, −0.00977] | −0.01263 [−0.01539, −0.00977] |
| Conditional KDE − Gaussian | −0.04504 [−0.05536, −0.03436] | −0.04508 [−0.05538, −0.03436] |
| Conditional KDE − pooled KDE | −0.03241 [−0.04147, −0.02296] | −0.03244 [−0.04150, −0.02296] |

Each bootstrap draw resamples the same seven-calendar-day blocks across stations. Within a draw, the equal-station estimate averages station means, and the equal-station-day estimate averages sampled station-days. This keeps shared weather dates paired and preserves regional correlation.

The archive reconstruction distinguishes midnight-to-midnight local standard time from the civil-time cutoff. The first replay audit identified 23- and 25-hour stored reporting windows at daylight-saving transitions. The corrected replay uses 24-hour windows everywhere. Boston's scores and coverage counts remained unchanged. [NWS Boston Daily Climatological Report description](https://www.weather.gov/box/product_descriptions)

No domestic station qualified for a second, governing-exact-only fit. The best-covered stations had fewer than the frozen 365 exact pre-holdout labels verified against exchange settlement. The measured weather comparison therefore uses timestamped NWS observations. The contract comparison evaluates the same fits against event-specific winners.

[Domestic station coverage and scores](tables/station-weather-scores.csv) · [International forecast coverage and exclusions](tables/international-coverage.csv)
