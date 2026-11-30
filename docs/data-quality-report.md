# Data-quality report

Source: NYC TLC yellow-taxi trip files, January to December 2025. Evidence: reports/quality_counts.csv, reports/quarantine_reasons.csv, reports/totals.json.

## Totals

| | Rows | Share |
| --- | --- | --- |
| Source rows | 48,722,602 | 100% |
| Accepted | 35,759,618 | 73.4% |
| Quarantined | 12,962,984 | 26.6% |

## Quarantine by month

The share was lowest in January (17.3%) and highest in June (31.3%). It was 28% or higher in May to September and again in December (30.3%). The rate is not stable, so month-to-month trip counts from accepted rows should be read with that in mind.

| Month | Quarantined |
| --- | --- |
| 2025-01 | 17.3% |
| 2025-02 | 24.2% |
| 2025-03 | 24.3% |
| 2025-04 | 21.5% |
| 2025-05 | 29.1% |
| 2025-06 | 31.3% |
| 2025-07 | 30.0% |
| 2025-08 | 28.3% |
| 2025-09 | 28.3% |
| 2025-10 | 25.5% |
| 2025-11 | 26.9% |
| 2025-12 | 30.3% |

## Why rows were quarantined

A row can carry more than one reason, so the shares below add up to more than 100%.

| Reason | Rows | Share of quarantined |
| --- | --- | --- |
| Missing or non-finite money field | 11,611,894 | 89.6% |
| Negative amount (held for review) | 2,856,043 | 22.0% |
| Invalid duration | 546,656 | 4.2% |
| Outside the source month | 214 | under 0.1% |

Largest single combination: missing money only, 9,560,302 rows.

## Rules applied

- Missing money fields are quarantined, never turned into zero.
- Negative amounts are held for review, not netted against other trips.
- Rows with an invalid duration are quarantined.
- Rows dated outside their source month are quarantined.
- Identical-looking rows inside one file are kept, because TLC gives no unique trip ID and they may be separate trips.

## Booking channel

The files have no booking-channel field. All 35,759,618 accepted records are "unknown". Hospital-booked and street-hail counts are 0 and are not guessed.

## What this means

Every chart, total and revenue figure describes accepted records only. A different null policy would change the population. That choice needs agreement from the mentor or data owner, then a rerun of the pipeline and the evidence.

## Checks that run automatically

Exact-money tests (with minus without minus charges equals zero in every zone), channel reconciliation on synthetic data, full-data reconciliation, dashboard data tests, and a second-run idempotence check.
