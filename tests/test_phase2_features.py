from datetime import datetime, timedelta

import duckdb
import pytest

from phase2.features import calendar, features, read_candidates


@pytest.fixture
def con():
    with duckdb.connect() as conn:
        conn.execute("CREATE TABLE zones AS SELECT 1 AS zone_id, 'A' borough UNION ALL SELECT 2, 'B'")
        conn.execute('CREATE TABLE trips(zone_id INT,pickup_datetime TIMESTAMP)')
        yield conn


def test_calendar_public_holiday_and_unresolvable_dst_hours():
    times = calendar(datetime(2025, 1, 1), datetime(2025, 11, 3)).set_index('hour')
    assert times.loc[datetime(2025, 1, 1, 10), 'us_federal_holiday']
    assert not times.loc[datetime(2025, 1, 2, 10), 'us_federal_holiday']
    assert times.loc[datetime(2025, 3, 9, 2), 'dst_gap']
    assert times.loc[datetime(2025, 11, 2, 1), 'dst_repeat']


def test_features_do_not_change_when_future_trips_are_added(con):
    origin = datetime(2025, 1, 8)
    con.execute('CREATE VIEW eligible AS SELECT * FROM trips')
    for delta in (168, 24, 1):
        con.execute('INSERT INTO trips VALUES (1, ?)', [origin - timedelta(hours=delta)])

    def build():
        features(con, origin=origin, coverage_start=datetime(2025, 1, 1))
        return con.execute('SELECT * FROM forecast_features ORDER BY zone_id,hour').fetchall()

    before = build()
    assert len(before) == 336
    con.execute('INSERT INTO trips SELECT 1, ? FROM range(100)', [origin])
    con.execute('INSERT INTO trips SELECT 2, ? FROM range(500)', [origin + timedelta(hours=167)])
    assert build() == before


def test_revalidate_parquet_fails_for_negative_fare(tmp_path):
    lookup = tmp_path / 'zones.csv'
    lookup.write_text('LocationID,Borough\n1,A\n')
    src = tmp_path / 'bad.parquet'
    with duckdb.connect() as c:
        c.execute('''COPY (SELECT 1 zone_id, 1 dropoff_zone_id, TIMESTAMP '2025-01-01' pickup_datetime,
                   TIMESTAMP '2025-01-01 01:00:00' dropoff_datetime, -1 fare_amount,
                   10 revenue_with_charges, 1 trip_distance) TO ? (FORMAT PARQUET)''', [str(src)])
        with pytest.raises(ValueError, match='revalidation'):
            read_candidates(c, [src], lookup)


def test_coverage_rejects_missing_month(tmp_path):
    from phase2.features import verify_coverage
    start, end = datetime(2025, 1, 1), datetime(2025, 4, 1)
    with pytest.raises(ValueError, match='partition'):
        verify_coverage([tmp_path / '2025-01.parquet', tmp_path / '2025-03.parquet'], start, end)
    verify_coverage([tmp_path / f'2025-0{i}.parquet' for i in (1, 2, 3)], start, end)


def test_output_calendar_columns_are_correct_for_issue_hour(con):
    con.execute('CREATE VIEW eligible AS SELECT * FROM trips')
    origin = datetime(2025, 7, 4, 18)
    features(con, origin=origin, coverage_start=datetime(2025, 6, 1))
    observed = con.execute('''SELECT hour_of_day, iso_weekday, month_of_year, weekend, us_federal_holiday
          FROM forecast_features WHERE zone_id=1 AND hour IN (?, ?) ORDER BY hour''',
                           [origin, origin+timedelta(days=1)]).fetchall()
    assert observed == [(18, 5, 7, False, True), (18, 6, 7, True, False)]


def test_no_feature_reads_issue_slot_even_if_it_changes(con):
    origin = datetime(2025, 1, 8)
    con.execute('CREATE VIEW eligible AS SELECT * FROM trips')

    def build():
        features(con, origin=origin, coverage_start=datetime(2025, 1, 1))
        return con.execute('SELECT * FROM forecast_features ORDER BY zone_id,hour').fetchall()

    before = build()
    con.execute('INSERT INTO trips SELECT 1, ? FROM range(100)', [origin])
    assert build() == before
