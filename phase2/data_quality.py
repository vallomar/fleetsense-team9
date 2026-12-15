"""Validate raw trip Parquet before handing it to a feature builder."""
import argparse
import csv
from datetime import datetime, timezone
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
CHECKS = Path(__file__).with_name('quality_checks.sql')
REQUIRED = {'tpep_pickup_datetime', 'tpep_dropoff_datetime', 'pulocationid',
            'dolocationid', 'trip_distance', 'fare_amount', 'total_amount'}


class QualityError(RuntimeError):
    """Inputs must be reviewed before features can run."""


def validate_then(build_features=None, *, root=ROOT):
    """Run the checks and call build_features(connection) only after a pass.

    The callback reads the validated raw_trips view on that connection. The audit
    database and CSV are local outputs; the table holds the latest audited run.
    Run one process at a time per root. A row rejection blocks this batch rather
    than silently adopting a threshold or changing Phase 1's filtering policy.
    """
    root = Path(root).resolve()
    output = root / 'data/phase2'
    output.mkdir(parents=True, exist_ok=True)
    log = output / 'quality_runs.csv'
    raw = root / 'data/raw'
    paths = sorted(str(p) for p in raw.glob('yellow_tripdata_*.parquet'))
    if not paths:
        raise QualityError('No raw Parquet files found')
    with duckdb.connect(str(output / 'quality.duckdb')) as con:
        con.execute('SET threads=2')
        con.read_csv(str(raw / 'taxi_zone_lookup.csv')).create_view('zones', replace=True)
        if not con.execute('SELECT count(LocationID) FROM zones').fetchone()[0]:
            raise QualityError('Zone lookup has no IDs')
        # Check each partition independently; one file cannot mask missing columns in another.
        for path in paths:
            missing = REQUIRED - {c.lower() for c in con.read_parquet(path).columns}
            if missing:
                raise QualityError(f'{Path(path).name}: missing required columns {sorted(missing)}')
        con.read_parquet(paths, filename=True, file_row_number=True, union_by_name=True).create_view(
            'raw_trips', replace=True
        )
        rows_in = con.execute('SELECT count(*) FROM raw_trips').fetchone()[0]
        query = CHECKS.read_text(encoding='utf-8')
        con.execute(f'CREATE OR REPLACE TABLE trip_quarantine AS SELECT * FROM ({query}) WHERE reason <> \'\'')
        rejected = con.execute('SELECT count(*) FROM trip_quarantine').fetchone()[0]
        valid = rows_in - rejected
        passed = rows_in > 0 and rejected == 0
        out = rows_in if passed else 0
        new = not log.exists() or log.stat().st_size == 0
        with log.open('a', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            if new:
                writer.writerow(['timestamp_utc', 'files', 'rows_in', 'rows_valid',
                                 'rows_quarantined', 'rows_out', 'status'])
            writer.writerow([datetime.now(timezone.utc).isoformat(timespec='seconds'), len(paths),
                             rows_in, valid, rejected, out, 'pass' if passed else 'blocked'])
        print(f'files={len(paths)} in={rows_in} valid={valid} quarantined={rejected} out={out}', flush=True)
        if not passed:
            raise QualityError('Batch blocked before feature generation; see quality.duckdb and quality_runs.csv')
        return build_features(con) if build_features is not None else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=ROOT)
    args = parser.parse_args()
    try:
        validate_then(root=args.root)
    except (QualityError, duckdb.Error) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
