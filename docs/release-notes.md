# Release notes: v1.0.0

Team No 9, FleetSense Phase 1. Owner: Omar Ahmed Mohamed.

## What is in this release

- Ingestion of all twelve 2025 NYC TLC yellow-taxi files (48,722,602 source rows) with file name and SHA-256 checks, so a rerun adds no rows.
- Validation with a quarantine table and published reason codes (reports/quarantine_reasons.csv). 35,759,618 rows accepted, 12,962,984 quarantined (26.6%).
- DuckDB warehouse and documented SQL in sql/.
- One canonical metric module (metrics/__init__.py) used by every output.
- Six charts with their data in reports/, and an anomaly decision log in docs/decisions/.
- CR-1: revenue with and without tolls and surcharges per pickup zone. With: $1,061,002,515.85. Without: $841,275,900.12. Charges: $219,726,615.73. The three numbers reconcile to the cent in every zone (tested).
- Streamlit dashboard (dashboard/): month range and zone filters, ranked zone table, hourly demand profile, CR-1 revenue view. Live: https://fleetsense-team9.streamlit.app/
- Automatic checks on every push (GitHub Actions workflow "tests").

## Known limits

- The client rule (hospital-booked trips reported apart from street-hail trips) is built into the data model and the dashboard, but the yellow-taxi data has no booking-channel field. Every accepted record is "unknown", so hospital and street counts are 0 and the unknown column holds the whole total. The split is never guessed from zone, payment type, rate code or vendor.
- All numbers describe accepted records only, not total city demand. Most quarantined rows have missing money fields.
- Revenue is passenger-charge revenue (includes recorded tax and card tips, no cash tips). It is not net operator earnings.
- The dashboard month filter works at month level. A zone-by-month cross filter needs trip-level data, which is not committed.
- NYC data describes New York taxis, not Harbourline's Newark fleet.

## Deployment note

The dashboard has its own dashboard/requirements.txt (streamlit and pandas only). The root requirements.txt pins numpy 2.2.6, which Streamlit Community Cloud tried to build from source on Python 3.14 and hung. The dashboard only reads committed CSVs, so it does not need the full pipeline stack.
