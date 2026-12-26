"""Estimate four-slot count interval coverage on the accepted trips."""
import argparse
import json
from pathlib import Path

import duckdb

SQL = '''
WITH boundaries AS (
 SELECT origin, origin - INTERVAL '49 days' AS first FROM (SELECT ?::TIMESTAMP AS origin)
), hourly AS (
 SELECT zone_id, date_trunc('hour', pickup_datetime) AS slot, count(*) AS n
 FROM trips, boundaries WHERE pickup_datetime >= first AND pickup_datetime < origin + INTERVAL '7 days'
 GROUP BY ALL
) , grid AS (
 SELECT z.zone_id, s.slot FROM zones z CROSS JOIN boundaries CROSS JOIN
 LATERAL range(first, origin + INTERVAL '7 days', INTERVAL '1 hour') s(slot)
), dense AS (
 SELECT g.zone_id, g.slot, coalesce(h.n,0) AS actual
 FROM grid g LEFT JOIN hourly h USING(zone_id,slot)
), weekly AS (
 SELECT *, lag(actual,168) OVER (PARTITION BY zone_id ORDER BY slot) AS forecast FROM dense
), shifts AS (
 SELECT zone_id, slot, sum(actual) OVER w AS actual, sum(forecast) OVER w AS forecast,
        count(forecast) OVER w AS available, count(actual) OVER w AS actual_slots
 FROM weekly WINDOW w AS (PARTITION BY zone_id ORDER BY slot ROWS BETWEEN CURRENT ROW AND 3 FOLLOWING)
), calibration AS (
 SELECT zone_id, quantile_cont(actual-forecast,0.1) lower_error,
        quantile_cont(actual-forecast,0.9) upper_error, count(*) AS calibration_windows
 FROM shifts,boundaries WHERE available=4 AND actual_slots=4
 AND slot + INTERVAL '3 hours' < origin GROUP BY zone_id
), scored AS (
 SELECT s.zone_id,s.actual,s.forecast, c.calibration_windows,
        greatest(0, floor(s.forecast+c.lower_error)) AS lo,
        greatest(0,ceil(s.forecast+c.upper_error)) AS hi
 FROM shifts s JOIN calibration c USING(zone_id), boundaries
 WHERE s.slot >= origin AND s.slot + INTERVAL '3 hours' < origin + INTERVAL '7 days'
 AND s.available=4 AND s.actual_slots=4
)
SELECT count(*) AS windows, avg(abs(actual-forecast)) AS shift_mae,
       avg(CAST(actual BETWEEN lo AND hi AS DOUBLE)) AS coverage,
       avg(hi-lo) AS mean_width, min(calibration_windows) AS min_calibration_windows
FROM scored
'''


def estimate(root):
    origins = ['2025-02-24', '2025-06-02', '2025-09-08', '2025-12-22']
    # The last fold's 49-day lookback starts Nov 3, after the local fall-back transition.
    with duckdb.connect() as con:
        con.execute('SET threads=2')
        paths = sorted((root/'data/clean').glob('*.parquet'))
        if [p.stem for p in paths] != [f'2025-{m:02d}' for m in range(1, 13)]:
            raise ValueError('all twelve complete 2025 partitions required')
        con.read_parquet([str(p) for p in paths]).create_view('trips')
        con.read_csv(str(root/'data/raw/taxi_zone_lookup.csv')).create_view('lookup')
        con.execute('CREATE TEMP VIEW zones AS SELECT DISTINCT LocationID AS zone_id FROM lookup WHERE LocationID IS NOT NULL')
        records=[]
        for origin in origins:
            result=con.execute(SQL,[origin]); values=result.fetchone()
            if values[0] != 265*165 or values[-1] != 42*24-3:
                raise ValueError('unexpected target or calibration coverage')
            records.append({'origin':origin, **dict(zip([x[0] for x in result.description], values))})
    return records


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=Path.cwd())
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    result = estimate(args.root)
    with args.output.open('x') as handle:
        json.dump(result,handle,indent=2)
