-- One output row per source row. Keep all observed reasons on rejected rows.
WITH zone_ids AS (SELECT DISTINCT LocationID FROM zones WHERE LocationID IS NOT NULL)
SELECT s.filename, s.file_row_number, s.tpep_pickup_datetime, s.tpep_dropoff_datetime,
       s.PULocationID, s.DOLocationID, s.trip_distance, s.fare_amount, s.total_amount,
       concat_ws('|',
  CASE WHEN NOT isfinite(s.tpep_pickup_datetime)
            OR NOT isfinite(s.tpep_dropoff_datetime)
            OR s.tpep_pickup_datetime IS NULL OR s.tpep_dropoff_datetime IS NULL
       THEN 'INVALID_TIMESTAMP' END,
  CASE WHEN isfinite(s.tpep_pickup_datetime) AND isfinite(s.tpep_dropoff_datetime)
       THEN CASE WHEN s.tpep_dropoff_datetime <= s.tpep_pickup_datetime
                      OR date_diff('microsecond', s.tpep_pickup_datetime,
                                   s.tpep_dropoff_datetime) > 86400000000
                 THEN 'INVALID_DURATION' END END,
  CASE WHEN pu.LocationID IS NULL OR do_zone.LocationID IS NULL
       THEN 'INVALID_ZONE' END,
  CASE WHEN s.trip_distance IS NULL OR NOT isfinite(s.trip_distance) OR s.trip_distance < 0
       THEN 'INVALID_DISTANCE' END,
  CASE WHEN s.fare_amount IS NULL OR NOT isfinite(s.fare_amount) OR s.fare_amount < 0
            OR s.total_amount IS NULL OR NOT isfinite(s.total_amount) OR s.total_amount < 0
       THEN 'INVALID_MONEY' END
) AS reason
FROM raw_trips s
LEFT JOIN zone_ids pu ON pu.LocationID = s.PULocationID
LEFT JOIN zone_ids do_zone ON do_zone.LocationID = s.DOLocationID
