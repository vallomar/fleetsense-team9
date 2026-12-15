"""Build a starter hourly lag feature from data that passed the quality gate."""
import argparse
from pathlib import Path

from phase2.data_quality import ROOT, QualityError, validate_then

# The prior hour must match the zone and exact timestamp. An absent hour stays
# unknown; this starter step makes no assumptions about gaps or zero demand.
FEATURE_SQL = '''
WITH hourly AS (
  SELECT PULocationID AS zone_id, date_trunc('hour', tpep_pickup_datetime) AS hour,
         count(*) AS trips
  FROM raw_trips
  GROUP BY 1, 2
)
SELECT h.zone_id, h.hour, previous.trips AS lag_1h,
       isodow(h.hour) AS iso_weekday, hour(h.hour) AS hour_of_day
FROM hourly h
LEFT JOIN hourly previous
  ON previous.zone_id = h.zone_id AND previous.hour = h.hour - INTERVAL '1 hour'
ORDER BY h.zone_id, h.hour
'''


def build_hourly(root, output):
    """Write a new feature artifact only after validation passes."""
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(f'Refusing to overwrite feature output: {output}')

    def features(con):
        output.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f'COPY ({FEATURE_SQL}) TO ? (FORMAT PARQUET)', [str(output)])

    validate_then(features, root=root)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default=ROOT, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        print(build_hourly(args.root, args.output))
    except (QualityError, FileExistsError) as error:
        parser.exit(1, f'{error}\n')
