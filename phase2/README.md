# Phase 2 raw trip quality gate

With the project's raw monthly Parquet files and TLC zone lookup in `data/raw/`, run:

```sh
python -m phase2.data_quality
python -m pytest -q
```

The gate checks timestamp presence and finiteness, trip duration, pickup and drop-off lookup membership, distance, and fare and total amounts. Every failed row has reason codes and a source filename/row number in `trip_quarantine` in `data/phase2/quality.duckdb`. `data/phase2/quality_runs.csv` records counts and status. Both outputs are local and ignored by Git.

A rejected row blocks the raw batch; `rows_out` is the number released to features, not the number that passed row-level checks. The feature entrypoint must call `validate_then(feature_builder)` instead of reading raw files directly. The callable is tested with a small example, but the project feature pipeline is not implemented here. No Phase 1 filtering policy or data is changed. To proceed with real features, use an explicitly approved, auditable cleanup policy and revalidate its output; do not relax the gate or reuse these counts as forecasting evidence.
