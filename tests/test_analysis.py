"""The chart queries in analyse.py, run on a tiny warehouse built in memory."""
import duckdb
import analyse


def warehouse(pickups):
    c = duckdb.connect()
    c.execute("CREATE TABLE fact_trips AS SELECT CAST(t AS TIMESTAMP) AS pickup_datetime FROM unnest(?) AS u(t)",
              [pickups])
    c.execute("CREATE TABLE dim_calendar AS SELECT DISTINCT CAST(pickup_datetime AS DATE) AS date, "
              "isodow(pickup_datetime) AS iso_weekday FROM fact_trips")
    c.execute("CREATE TABLE dim_zones AS SELECT 1 AS LocationID, 'Zone A' AS Zone")
    c.execute("CREATE TABLE by_zone AS SELECT 1 AS zone_id, 4 AS trips, 0 AS charges, 0 AS revenue_with_charges")
    return c


def test_hourly_chart_is_per_loaded_day_not_per_365():
    # two days of data, three trips at 08:00 in all: 1.5 trips per day, not 3/365
    c = warehouse(["2025-03-03 08:10", "2025-03-03 08:40", "2025-03-04 08:05", "2025-03-04 17:00"])
    hour = analyse.chart_data(c)["hour"].set_index("bucket")["trips"]
    assert hour[8] == 1.5
    assert hour[17] == 0.5


def test_importing_analyse_does_not_need_the_warehouse():
    # the charts are built by main(); importing the module for its queries opens nothing
    assert callable(analyse.main) and "hour" in analyse.queries


def test_weekday_bars_are_named_by_their_own_day():
    # Tue 2025-03-04 and Thu 2025-03-06 only: the bars are Tue and Thu, not Mon and Tue
    c = warehouse(["2025-03-04 08:00", "2025-03-06 09:00"])
    buckets = analyse.chart_data(c)["weekday"]["bucket"]
    assert analyse.bar_labels("weekday", buckets) == ["Tue", "Thu"]
    assert analyse.bar_labels("weekday", range(1, 8)) == analyse.WEEKDAYS
    assert analyse.bar_labels("hour", [0, 23]) == ["0", "23"]
