# Sample prices

Three ERCOT operating days, 2026-07-14 to 2026-07-16 (Central time), at the `HB_NORTH` hub.
Used by `make demo` and by the tests; small enough to read.

| File | Rows | Columns |
|---|---|---|
| `real_time_15min.csv` | 288 quarter-hours | `energy`: real-time settlement point price, $/MWh; then the real-time clearing price for capacity of each ancillary service, $/MW per hour |
| `day_ahead_hourly.csv` | 72 hours | the same columns from the day-ahead market |

`interval_start_utc` is the start of each interval in UTC; the first operating day starts at
05:00 UTC.

## Where they come from

ERCOT's public market reports, as published on ercot.com:

| Column | Report |
|---|---|
| real-time `energy` | NP6-905-CD, settlement point prices |
| real-time services | NP6-331-CD, real-time clearing prices for capacity |
| day-ahead `energy` | NP4-190-CD, day-ahead settlement point prices |
| day-ahead services | NP4-188-CD, day-ahead clearing prices for capacity |

The values are as ERCOT posted them, with no adjustment. Where a value was posted more than
once, the last posting is used.

## Limits

- A hub price stands in for a resource's own node: no basis or congestion.
- ERCOT pays a real-time award its clearing price plus a reliability deployment price adder
  (docs/MODEL.md, ERCOT real time, rule 4). These files hold the clearing price as reported;
  whether that includes the adder has not been checked.
- Three mild summer days. They are here to exercise the settlement, not to represent a year.
