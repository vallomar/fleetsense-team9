# Phase 2 summary (Team No 9, FleetSense)

Owner: Omar Ahmed Mohamed. Written 7 December 2026, week 1 of Phase 2.

## Goal
Forecast how many taxi trips will start in each NYC taxi zone, for every hour of the next seven days. Serve the forecast through a FastAPI service and judge it fairly: every model is scored against a seasonal-naive baseline (same hour, same weekday, last week) on rolling backtest folds, and no feature may use information from after the forecast time. The release is v2.0.0, due 7 January 2027 (11:59 pm IST). The first milestone is the updated design document, approved by the mentor on 9 December.

## Data window
We build on the Phase 1 warehouse: the twelve 2025 NYC TLC yellow-taxi monthly Parquet files (Jan to Dec 2025, about 36 million accepted trips after validation). Backtests split by time only: train on earlier months, test on later ones. The program does not fix a data window itself, so this choice is ours and goes in the design document and decision log.

## Business question (client: Lantern Roadside Assist)
Lantern's dispatchers do not need every zone number. They need to know which ten zones will be busiest in the next four-hour shift. We produce a rolling top-ten zone ranking per shift, return it from the API, and measure in the backtest how often our top ten matches the actual top ten for the same shift.
