import csv

import duckdb
import pytest

from phase2.data_quality import QualityError, validate_then


def write_batch(root, *, bad=False, omit_fare=False):
    raw = root / 'data/raw'
    raw.mkdir(parents=True)
    # Duplicate lookup IDs must never duplicate input rows.
    (raw / 'taxi_zone_lookup.csv').write_text('LocationID,Zone\n1,A\n1,A\n2,B\n')
    with duckdb.connect() as con:
        con.execute('''CREATE TABLE trips AS SELECT
          TIMESTAMP '2025-01-01 12:00:00' tpep_pickup_datetime,
          TIMESTAMP '2025-01-01 12:10:00' tpep_dropoff_datetime,
          1 PULocationID, 2 DOLocationID, 1.5 trip_distance,
          10.0 fare_amount, 12.0 total_amount''')
        if bad:
            con.execute('''INSERT INTO trips VALUES
              ('2025-01-01 12:00:00', '2025-01-01 11:59:00', 1, 2, 1, 10, 12),
              ('2025-01-01 12:00:00', '2025-01-01 12:10:00', 999, 2, NULL, 10, 12),
              (NULL, '2025-01-01 12:10:00', 1, 2, 1, -1, 12)''')
        if omit_fare:
            con.execute('ALTER TABLE trips DROP COLUMN fare_amount')
        con.execute('COPY trips TO ? (FORMAT PARQUET)', [str(raw / 'yellow_tripdata_2025-01.parquet')])


def test_rejected_rows_are_audited_before_features(tmp_path):
    write_batch(tmp_path, bad=True)
    with pytest.raises(QualityError, match='Batch blocked'):
        validate_then(lambda _: pytest.fail('features ran'), root=tmp_path)
    with duckdb.connect(str(tmp_path / 'data/phase2/quality.duckdb'), read_only=True) as con:
        rows = con.execute('SELECT reason FROM trip_quarantine ORDER BY file_row_number').fetchall()
    assert rows == [('INVALID_DURATION',), ('INVALID_ZONE|INVALID_DISTANCE',),
                    ('INVALID_TIMESTAMP|INVALID_MONEY',)]
    with (tmp_path / 'data/phase2/quality_runs.csv').open() as handle:
        row = next(csv.DictReader(handle))
    assert tuple(row[k] for k in ('rows_in', 'rows_valid', 'rows_quarantined', 'rows_out', 'status')) == (
        '4', '1', '3', '0', 'blocked'
    )


def test_valid_data_reaches_feature_step(tmp_path):
    write_batch(tmp_path)
    counts = validate_then(
        lambda con: con.execute('SELECT PULocationID, count(*) FROM raw_trips GROUP BY 1').fetchall(),
        root=tmp_path,
    )
    assert counts == [(1, 1)]


def test_missing_column_blocks_features(tmp_path):
    write_batch(tmp_path, omit_fare=True)
    with pytest.raises(QualityError, match='missing required columns.*fare_amount'):
        validate_then(lambda _: pytest.fail('features ran'), root=tmp_path)
