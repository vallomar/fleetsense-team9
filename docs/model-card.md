# Model card, FleetSense forecast v2.0.0

**Intended use.** Seven-day planning of accepted yellow-taxi pickups per NYC taxi zone, hourly and in four-hour shifts. A planning aid, not a dispatch guarantee.

**Model.** LightGBM correction (absolute-error loss) on the median of the same hour in the previous four weeks. Every trip input is at least 168 hours old at forecast time.

**Training data.** 2025 NYC TLC yellow-taxi trips that pass the quality checks, plus scheduled arrival times at JFK and LGA (BTS Reporting Carrier On-Time Performance). Data version `c66c539dd48f7b38`, seed 2026. Data files are not in Git.

## Backtest (four rolling-origin folds of 7 days)

Overall MAE 2.7757 trips per zone-hour against 4.032 for seasonal-naive.

| Segment | Model MAE | Seasonal-naive MAE |
|---|---:|---:|
| fold 1 (2025-04-14) | 2.7648 | 3.3428 |
| fold 2 (2025-07-14) | 2.4485 | 2.8872 |
| fold 3 (2025-10-13) | 2.717 | 3.3254 |
| fold 4 (2025-12-01) | 3.1724 | 6.5725 |

### By borough

| Segment | Model MAE | Seasonal-naive MAE |
|---|---:|---:|
| Bronx | 0.3636 | 0.4909 |
| Brooklyn | 0.6342 | 0.8203 |
| EWR | 0.6338 | 0.8333 |
| Manhattan | 8.1186 | 12.1479 |
| N/A | 1.5051 | 1.8899 |
| Queens | 1.6809 | 2.2103 |
| Staten Island | 0.0064 | 0.0109 |
| Unknown | 2.7953 | 3.6741 |

### By hour band

| Segment | Model MAE | Seasonal-naive MAE |
|---|---:|---:|
| 00:00-05:59 | 1.3327 | 1.8732 |
| 06:00-11:59 | 2.4626 | 3.5716 |
| 12:00-17:59 | 3.4617 | 4.9538 |
| 18:00-23:59 | 3.8456 | 5.7294 |

### Airport zones

| Segment | Model MAE | Seasonal-naive MAE |
|---|---:|---:|
| JFK | 40.4473 | 52.8512 |
| LGA | 38.8412 | 53.0223 |

Segments worse than seasonal-naive: none.

## Airport wave hours (the business question)

*When will a flight wave flood an airport pickup zone?* A wave hour is one where JFK or LGA pickups reach the 90th percentile of that zone's previous 49 days. Four rolling-origin folds, 1344 zone-hours, 187 wave hours. Script: `phase2/client_eval.py`, which logs each fold to MLflow.

| Zone | Forecast | MAE | WAPE | Wave recall | Wave precision |
|---|---|---:|---:|---:|---:|
| Both | model | 39.64 | 20.1% | 29.4% | 66.3% |
| Both | seasonal-naive | 52.94 | 26.9% | 28.9% | 50.0% |
| JFK | model | 40.45 | 17.1% | 41.5% | 75.6% |
| JFK | seasonal-naive | 52.85 | 22.4% | 31.7% | 51.0% |
| LGA | model | 38.84 | 24.6% | 20.0% | 55.3% |
| LGA | seasonal-naive | 53.02 | 33.6% | 26.7% | 49.1% |

The model has lower error and fewer false alarms, but it misses about seven in ten wave hours, and at LGA it catches fewer than seasonal-naive does. In the December fold it caught 2 of 65. Do not use it as a wave alarm.

## Four-hour intervals

Calibrated per zone on the errors of the six weeks before each forecast. Observed coverage at 80% was 89.2% over 44520 shifts (at 95%: 96.9%). The intervals are wider than the level asks for.

## Known weaknesses

- Scheduled arrivals add almost nothing to accuracy; the four-week median alone does about as well.
- The arrival table covers US reporting carriers only, so international flights are missing.
- It is the published schedule as recorded afterwards; late schedule changes are not reconstructed.
- Rows rejected by quality checks are not counted, so this is not total demand.

## When not to trust it

Holiday weeks, severe weather, daylight-saving transitions, and any date far from 31 December 2025, where the data ends.

## Top ten zones per four-hour shift

`GET /shifts/top?start=2026-01-01T16:00:00` returns the ten zones with the highest forecast for that shift.
`GET /metrics/ranking` lists, for every backtest shift, the forecast top ten and the actual top ten.

Mean number of actual top-ten zones found, out of 10, over the four backtest weeks (42 shifts each):

| Fold start | Model | Seasonal-naive |
| --- | --- | --- |
| 2025-04-14 | 8.90 | 8.74 |
| 2025-07-14 | 9.12 | 8.88 |
| 2025-10-13 | 8.90 | 8.64 |
| 2025-12-01 | 8.81 | 7.81 |
| All 168 shifts | 8.93 | 8.52 |

This counts which zones are in the list, not their exact order. Zones 264 and 265 (unknown or outside
New York) are left out, and ties go to the lower zone id.

## Clinic-hours and overnight totals

Each zone forecast is also given as two totals: clinic hours (06:00 to 22:00) and overnight (22:00 to
06:00 the next morning), New York time. An overnight window is dated by the evening it starts on.

- `GET /forecast/{zone_id}/windows` returns each window and the two seven-day totals. `GET /forecast/{zone_id}`
  carries the same fields. The first and last overnight windows are cut off by the forecast horizon and are
  marked `complete: false`.
- `GET /metrics/windows/{zone_id}` shows forecast against actual trips for every window of the week starting
  1 December 2025.
- `GET /metrics/windows` gives the mean absolute error per window over the four backtest weeks, complete
  windows only, named zones 1 to 263:

| Window | Zone-windows | Model MAE | Seasonal-naive MAE |
| --- | --- | --- | --- |
| Clinic hours (16 h) | 7,364 | 30.05 | 48.29 |
| Overnight (8 h) | 6,312 | 10.55 | 17.02 |

These are totals without prediction intervals. The four-hour intervals do not apply to them.
