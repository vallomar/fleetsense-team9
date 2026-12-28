# Runbook

## Rebuild everything from the official files

Python 3.11+ recommended.

1. `pip install -r requirements.txt`
2. `python download_data.py` (about 830 MB into data/raw; data never goes into Git)
3. `python run.py` (validate, quarantine, load, build aggregates and SQL outputs)
4. `python analyse.py` (six charts and chart CSVs in reports/)
5. `python -m pytest -q` (all tests must pass)
6. `python run.py` again. The second run must add no rows (reports/idempotence_second_run.txt is the evidence from the last run).

`make ingest`, `make validate` and `make analysis` run the same steps.

## Add a new month

Add the official file URL to sources.json, download it to data/raw, then run steps 3 to 6. A source file whose SHA-256 differs from the one on record fails closed and must be reviewed by a person before it is loaded.

## Run the dashboard locally

`pip install streamlit pandas` then `streamlit run dashboard/app.py`. It reads the committed CSVs in reports/ only.

## Deployed dashboard

- URL: https://fleetsense-team9.streamlit.app/ (Streamlit Community Cloud, free tier, GitHub account vallomar).
- Source: repo vallomar/fleetsense-team9, branch main, file dashboard/app.py. Dependencies: dashboard/requirements.txt.
- It redeploys when main changes. If the page is stuck on "your app is in the oven" or shows an error: open share.streamlit.io, open the app menu, read the logs, then use Reboot.
- Free apps go to sleep when unused. Opening the URL wakes it, which can take a minute.
- To refresh the numbers: rerun the pipeline, commit the new reports/*.csv, push.

## Release

CI must pass on main, then tag: `git tag v1.0.0 && git push origin v1.0.0`. The tag v1.0.0 exists and CI passed on it.

## Failure modes

| Symptom | Likely cause | Action |
| --- | --- | --- |
| run.py stops on a changed source file | TLC replaced a file | Review the new file, then update its recorded SHA-256 on purpose |
| Quarantine share jumps | Upstream schema or null change | Read reports/quarantine_reasons.csv, do not relax rules silently |
| Channel reconciliation fails | Real channel data contains values the model does not know | Fix the channel mapping, keep unknown separate |
| Dashboard build hangs | Heavy pinned packages built from source | Keep dashboard/requirements.txt small |
| CI not running | GitHub Actions blocked on the account | Check account billing and Actions settings |
| download_data.py prints "the file on disk is not a Parquet file" | An earlier download saved an HTML error page under the .parquet name | Nothing to do: the file is deleted and downloaded again |
| download_data.py stops with "the server did not send a Parquet file" | The CDN or a proxy answered with an error page | Check the URL in sources.json in a browser, then run it again |
| run.py stops with "rows read but ... loaded + ... quarantined" | A row matched both the clean and the quarantine filter, or neither | Fix the reason_code checks in run.py; the ingestion manifest was not updated for that file |
