# Runbook, forecast service v2.0.0

## Run locally

    pip install -r service/requirements.txt
    uvicorn service.app:app --port 8000

Open `/docs` for the API. The service reads only `service/forecast.json`.

## Rebuild the forecast

1. Build the cleaned monthly files (`python download_data.py`, `python run.py`).
2. Download the BTS "Reporting Carrier On-Time Performance" monthly zips for January 2025 to January
   2026 from transtats.bts.gov into `data/arrivals/`.
3. `pip install -r requirements-phase2.txt`
4. `python -m phase2.release --trips data/clean --arrivals data/arrivals`
5. `python -m pytest -q`, commit the new `service/forecast.json`; Vercel redeploys from `main` (root directory `service`).

## Score the airport wave hours

    python -m phase2.client_eval --trips data/clean --arrivals data/arrivals --output runs/client-eval

The output folder must not exist yet. It holds `scores.json` and the MLflow database.

## Check a deployment

`/health` answers 200, `/version` shows the expected data version, `/forecast/132` returns 168 rows.

## When something is wrong

- Service will not start: the artifact is missing or not valid JSON. Redeploy the last good commit.
- `no scheduled arrivals for the forecast week`: the January arrival file is missing.
- Forecasts look stale: `data_as_of` shows the last hour of data used. There is no live data feed.
- Roll back: redeploy the previous tag.
