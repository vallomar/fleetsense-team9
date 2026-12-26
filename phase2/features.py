"""Calendar, input checks and leakage-safe hourly features (New York civil time)."""
import hashlib
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar

NY = ZoneInfo('America/New_York')
HORIZON = 168


def read_candidates(con, paths, lookup):
    con.read_parquet([str(p) for p in paths]).create_view('trips')
    con.read_csv(str(lookup)).create_view('zone_lookup')
    con.execute('CREATE TEMP TABLE zones AS SELECT CAST(LocationID AS INTEGER) AS zone_id, '
                'min(Borough) AS borough FROM zone_lookup GROUP BY 1')
    bad = con.execute('''SELECT count(*) FROM trips t LEFT JOIN zones z USING (zone_id)
        LEFT JOIN zones d ON t.dropoff_zone_id = d.zone_id
        WHERE z.zone_id IS NULL OR d.zone_id IS NULL OR pickup_datetime IS NULL
        OR dropoff_datetime IS NULL OR NOT isfinite(pickup_datetime) OR NOT isfinite(dropoff_datetime)
        OR date_diff('microsecond', pickup_datetime, dropoff_datetime) NOT BETWEEN 1 AND 86400000000
        OR trip_distance IS NULL OR NOT isfinite(trip_distance) OR trip_distance < 0
        OR fare_amount IS NULL OR NOT isfinite(fare_amount) OR fare_amount < 0
        OR revenue_with_charges IS NULL OR NOT isfinite(revenue_with_charges) OR revenue_with_charges < 0''').fetchone()[0]
    if bad:
        raise ValueError(f'{bad} input rows fail Phase 2 revalidation')
    count = con.execute('SELECT count(*) FROM trips').fetchone()[0]
    if count == 0 or con.execute('SELECT count(*) FROM zones WHERE zone_id IS NOT NULL').fetchone()[0] == 0:
        raise ValueError('empty input or zone lookup')
    return count


def calendar(start, end):
    """NY civil labels. A nonexistent slot has no actual; a repeated slot is flagged."""
    hours = pd.date_range(start, end, freq='h', inclusive='left')
    holidays = set(USFederalHolidayCalendar().holidays(start=start.date(), end=end.date()).date)
    rows = []
    for value in hours:
        h = value.to_pydatetime()
        a, b = (h.replace(tzinfo=NY, fold=i) for i in (0, 1))
        valid = [x.astimezone(timezone.utc).astimezone(NY).replace(tzinfo=None) == h for x in (a, b)]
        rows.append((h, not any(valid), all(valid) and a.utcoffset() != b.utcoffset(), h.date() in holidays))
    return pd.DataFrame(rows, columns=['hour', 'dst_gap', 'dst_repeat', 'us_federal_holiday'])


FEATURES = '''WITH dense AS (
  SELECT z.*, h.*, CASE WHEN h.hour < ? AND NOT (h.dst_gap OR h.dst_repeat) THEN coalesce(t.trips, 0) END AS available
  FROM zones z CROSS JOIN hours h LEFT JOIN history t USING (zone_id, hour)
), lagged AS (
  SELECT *, lag(available, 1) OVER w AS lag_1h, lag(available, 24) OVER w AS lag_24h,
       lag(available, 168) OVER w AS lag_168h,
       CASE WHEN count(available) OVER r = 24 THEN avg(available) OVER r END AS rolling_mean_24h
  FROM dense WINDOW w AS (PARTITION BY zone_id ORDER BY hour),
       r AS (PARTITION BY zone_id ORDER BY hour ROWS BETWEEN 24 PRECEDING AND 1 PRECEDING)
)
SELECT zone_id, borough, hour, hour(hour) AS hour_of_day, isodow(hour) AS iso_weekday,
       month(hour) AS month_of_year, isodow(hour) >= 6 AS weekend, us_federal_holiday, dst_gap,
       dst_repeat, lag_1h, lag_24h, lag_168h, rolling_mean_24h FROM lagged WHERE hour >= ? ORDER BY zone_id, hour'''


def features(con, *, origin, coverage_start, horizon=HORIZON):
    if origin.tzinfo or coverage_start.tzinfo or any((origin.minute, origin.second, origin.microsecond,
                                                       coverage_start.minute, coverage_start.second, coverage_start.microsecond)):
        raise ValueError('use naive whole-hour New York civil labels')
    if not 1 <= horizon <= HORIZON or coverage_start > origin - timedelta(hours=168):
        raise ValueError('need at least 168 hours of past source coverage and a 1–168 hour horizon')
    end = origin + timedelta(hours=horizon)
    con.register('hours', calendar(origin - timedelta(hours=168), end))
    con.execute('''CREATE OR REPLACE TEMP TABLE history AS
       SELECT zone_id, date_trunc('hour', pickup_datetime) AS hour, count(*) trips
       FROM eligible WHERE pickup_datetime >= ? AND pickup_datetime < ? GROUP BY ALL''',
                [origin - timedelta(hours=168), origin])
    con.execute('CREATE OR REPLACE TEMP TABLE forecast_features AS ' + FEATURES, [origin, origin])


def data_digest(paths):
    h = hashlib.sha256()
    for path in paths:
        h.update(path.name.encode() + b'\0')
        with path.open('rb') as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b''):
                h.update(chunk)
    return h.hexdigest()


def verify_coverage(paths, start, end):
    """Require contiguous, named calendar-month partitions for zero-fill safety."""
    def month_after(v):
        return datetime(v.year + (v.month == 12), 1 if v.month == 12 else v.month + 1, 1)
    if start >= end or start != datetime(start.year, start.month, 1) or end != datetime(end.year, end.month, 1):
        raise ValueError('declare coverage as a nonempty month-aligned half-open range')
    expected = []
    cur = start
    while cur < end:
        expected.append(cur.strftime('%Y-%m'))
        cur = month_after(cur)
    if [p.stem for p in paths] != expected:
        raise ValueError('coverage must match every monthly Parquet partition exactly')
