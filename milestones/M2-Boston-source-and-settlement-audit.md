# M2 · Boston source and settlement audit

Recorded November 28, 2026. The 12 UTC GFS MOS extraction identified 1,764 next-day forecasts out of 1,765 target dates. The raw KBOS MOS CSV contains 148,092 rows. The 12 UTC run’s next-day maximum is the N/X value displayed at a 36-hour projection, with a Boston valid window from 07:00 to 19:00 local standard time. The nominal MOS availability under the frozen lag is 17:00 UTC on the prior day. The study cutoff is 20:00 UTC during daylight-saving time and 21:00 UTC during standard time. [IEM MOS archive](https://mesonet.agron.iastate.edu/mos/) · [NOAA GFS MOS technical bulletin](https://www.weather.gov/media/mdl/mdltpb05-03.pdf)

| Target year | Expected dates | Valid forecast |
| --- | ---: | ---: |
| 2022 | 365 | 365 |
| 2023 | 365 | 365 |
| 2024 | 366 | 366 |
| 2025 | 365 | 364 |
| 2026 through October | 304 | 304 |

The IEM AFOS ZIP contains 3,657 CLIBOS text records for the bulk retrieval. Keep the original text and use the archive timestamps to distinguish versions. [IEM NWS text archive](https://mesonet.agron.iastate.edu/cgi-bin/afos/retrieve.py?help=)

## Exchange metadata

The live and historical API listings returned 298 events and 1,830 markets before the study-date filter. The study window contains 269 dated Boston events from February 5 through October 31, 2026. All 269 had six exhaustive integer bins, a single settled YES winner, and binary payouts. The event-specific sources were NWS on 190 dates and The Weather Company on 79 dates. August 14 was the first Boston event naming The Weather Company. The numeric expiration value was present, consistent across bins, and inside the winning bin for 268 events.

The Weather Company public climate feed returned 119 exact Boston highs from August 1 through November 27, including one revised result. Its issue-time field was empty throughout the sample. The 78 official feed values with a corresponding exchange expiration value agreed exactly. The October 24 event had a verified winner and no numeric expiration value, while the feed displayed a revised high. Retain its winner for contract scoring and exclude the exact high from the strict governing numeric cohort. The exchange terms distinguish the numeric underlying value from the dollar payout. [Weather Company climate feed](https://weather.com/kalshi) · [Kalshi contract terms](https://assets.kalshi.com/contract_terms/GLOBALTEMPERATURE.pdf) · [Kalshi historical data API](https://docs.kalshi.com/getting_started/historical_data)

The cutoff-to-settlement lead time across the 269 events ranged from 38.54 to 92.58 hours. The median was 39.54 hours and the interquartile interval was 39.20 to 39.55 hours. The median was 15.54 hours longer than the proposal’s 24-hour target.

## Input checksums

- KBOS MOS CSV SHA-256 `00d546030d4d77f7ab72e9abadb000aa639444c3fcd843afa5089f8e8f2d77cd`
- CLIBOS raw-text ZIP SHA-256 `81b6d0ff51df455040ce8c7b263cac7665ca52a43a68a4e3fdc58756ecf54f20`
- Kalshi event export SHA-256 `3b67c967555ec93fe753239d7ff009b2463de93bf124bee2254861bd742471d1`
- Kalshi historical market export SHA-256 `0a70772801ffaa34bf606ffb1c1098da206d16e602d1bb4e7c9cd488612220a8`
- Kalshi live market export SHA-256 `fc83cb646e34e45dd788b843e2ecbe073d0eeb72a8be8557e6b7aab8a4329ef8`

Quote acquisition and scoring are subsequent checkpoints. Raw downloads and per-date derived observations are kept outside Git.
