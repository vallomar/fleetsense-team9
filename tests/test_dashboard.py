import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import pandas as pd
import pytest
import data


def test_zone_table_and_split():
    z = data.zone_table()
    assert len(z) == 262
    assert data.channel_split_ok(z)
    assert data.cr1_ok(z)
    assert z["zone"].notna().all()


def test_totals_match_published():
    z = data.zone_table()
    assert z["trips"].sum() == 35759618
    assert round(z["revenue_with_charges"].sum(), 2) == 1061002515.85
    assert round(z["charges"].sum(), 2) == 219726615.73


def test_rank_and_filter():
    z = data.zone_table()
    r = data.rank_zones(z, top=5)
    assert list(r["rank"]) == [1, 2, 3, 4, 5]
    assert r.iloc[0]["zone_id"] == 132
    assert len(data.filter_zones(z, [132, 237])) == 2
    assert len(data.filter_zones(z, None)) == len(z)


def test_month_range_and_hours():
    m = data.load("by_month")
    assert len(data.month_range(m, "2025-03", "2025-05")) == 3
    assert len(data.hourly_profile()) == 24


def test_zone_concentration():
    z = data.zone_table()
    top10 = data.zone_concentration(z, 10)
    assert 0.40 < top10 < 0.41  # published: top 10 zones carry 40.4% of accepted trips
    assert data.zone_concentration(z, len(z)) == 1.0
    assert data.zone_concentration(z.iloc[0:0], 10) == 0.0


def test_revenue_per_trip_and_share():
    z = data.revenue_per_trip(data.zone_table())
    assert abs(z["share_of_trips"].sum() - 1.0) < 1e-3
    assert (z["revenue_per_trip"] >= 0).all()
    jfk = z[z["zone_id"] == 132].iloc[0]
    assert jfk["revenue_per_trip"] > 70  # airport trips are far above the city average of about $30


def test_peak_hours():
    hours = data.hourly_profile()
    peaks = data.peak_hours(hours, 3)
    assert peaks[0] == 18  # busiest hour in analysis_summary.json
    assert len(peaks) == 3 and len(set(peaks)) == 3


def test_weekday_profile():
    w = data.weekday_profile()
    assert list(w["weekday"]) == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    assert int(w["trips"].sum()) == 35_759_618
    assert abs(w["share_of_trips"].sum() - 1) < 1e-4


def test_busiest_weekday():
    w = data.weekday_profile()
    assert data.busiest_weekday(w) == "Thu"
    assert data.busiest_weekday(w.assign(trips=[1, 9, 2, 3, 4, 5, 6])) == "Tue"
    assert data.busiest_weekday(w.iloc[0:0]) is None
    assert data.busiest_weekday(w.assign(trips=0)) is None  # all-zero week used to name Monday


def test_month_over_month():
    mom = data.month_over_month(data.load("by_month"))
    assert len(mom) == 12
    assert pd.isna(mom.loc[0, "trips_change_pct"])
    feb = mom[mom["month"] == "2025-02"].iloc[0]
    assert feb["trips_change_pct"] == round((2710404 / 2873591 - 1) * 100, 1)


def test_biggest_trip_swing():
    mom = data.month_over_month(pd.DataFrame({
        "month": ["2025-01", "2025-02", "2025-03"],
        "trips": [100, 150, 140],
        "revenue_with_charges": [1.0, 2.0, 2.0]}))
    assert data.biggest_trip_swing(mom) == ("2025-02", 50.0)
    assert data.biggest_trip_swing(mom.head(1)) is None


def test_quarantine_by_month():
    qm = data.quarantine_by_month()
    assert len(qm) == 12
    assert list(qm["month"]) == sorted(qm["month"])
    assert (qm["rows_in"] == qm["rows_loaded"] + qm["rows_quarantined"]).all()
    jan = qm.iloc[0]
    assert jan["quarantine_pct"] == round(601635 / 3475226 * 100, 1)


def test_worst_quarantine_month():
    qm = pd.DataFrame({"month": ["2025-01", "2025-02"], "quarantine_pct": [10.0, 32.5]})
    assert data.worst_quarantine_month(qm) == ("2025-02", 32.5)
    assert data.worst_quarantine_month(qm.head(0)) is None


def test_quarantine_reasons_splits_combined_codes():
    qr = data.quarantine_reasons()
    by = dict(zip(qr["reason"], qr["records"]))
    assert by["MISSING_OR_NONFINITE_MONEY"] == 9560302 + 2049352 + 2055 + 185
    assert by["NEGATIVE_AMOUNT_REVIEW"] == 2049352 + 806460 + 185 + 44 + 2
    assert by["OUTSIDE_SOURCE_MONTH"] == 212 + 2
    assert qr.iloc[0]["reason"] == "MISSING_OR_NONFINITE_MONEY"
    assert list(qr["records"]) == sorted(qr["records"], reverse=True)


def test_top_quarantine_reason():
    qr = pd.DataFrame({"reason": ["A", "B"], "records": [5, 20], "share_of_quarantined": [0.2, 0.8]})
    assert data.top_quarantine_reason(qr) == ("B", 0.8)
    assert data.top_quarantine_reason(qr.head(0)) is None


def test_zones_to_csv_adds_share_and_round_trips():
    import io
    z = data.zone_table()
    total = int(z["trips"].sum())
    r = data.rank_zones(z, top=5)
    back = pd.read_csv(io.StringIO(data.zones_to_csv(r, total)))
    assert len(back) == 5
    assert list(back["rank"]) == [1, 2, 3, 4, 5]
    assert back.iloc[0]["zone_id"] == 132
    assert abs(back.iloc[0]["share_of_all_trips_pct"] - 1911208 / total * 100) < 0.01


def test_zones_to_csv_without_total_and_empty():
    z = data.zone_table()
    plain = data.zones_to_csv(data.rank_zones(z, top=3))
    assert "share_of_all_trips_pct" not in plain.splitlines()[0]
    empty = data.zones_to_csv(data.rank_zones(z, top=3).iloc[0:0], 100)
    assert len(empty.strip().splitlines()) == 1


def test_hours_covering_share_small_case():
    h = pd.DataFrame({"hour": [0, 1, 2, 3], "avg_trips_per_day": [10, 40, 30, 20]})
    assert data.hours_covering_share(h, 0.4) == [1]
    assert data.hours_covering_share(h, 0.5) == [1, 2]
    assert data.hours_covering_share(h, 0.7) == [1, 2]
    assert data.hours_covering_share(h, 1.0) == [1, 2, 3, 0]
    assert data.hours_covering_share(h.assign(avg_trips_per_day=0)) == []


def test_hours_covering_share_rejects_bad_share_and_real_data():
    import pytest
    h = data.hourly_profile()
    with pytest.raises(ValueError):
        data.hours_covering_share(h, 0)
    with pytest.raises(ValueError):
        data.hours_covering_share(h, 1.5)
    half = data.hours_covering_share(h, 0.5)
    assert half[0] == 18
    got = h.set_index("hour").loc[half, "avg_trips_per_day"].sum() / h["avg_trips_per_day"].sum()
    assert got >= 0.5
    assert len(half) < 24


def test_quarantine_by_month_empty_file_is_zero_not_inf(tmp_path):
    pd.DataFrame({
        "file": ["yellow_tripdata_2025-01.parquet", "yellow_tripdata_2025-02.parquet"],
        "rows_in": [10, 0], "rows_loaded": [8, 0], "rows_quarantined": [2, 0],
    }).to_csv(tmp_path / "quality_counts.csv", index=False)
    qm = data.quarantine_by_month(tmp_path)
    assert list(qm["quarantine_pct"]) == [20.0, 0.0]
    assert data.worst_quarantine_month(qm) == ("2025-01", 20.0)


def test_month_over_month_after_an_empty_month_is_nan_not_inf():
    mom = data.month_over_month(pd.DataFrame({
        "month": ["2025-01", "2025-02", "2025-03"],
        "trips": [0, 100, 150],
        "revenue_with_charges": [0.0, 10.0, 5.0]}))
    assert pd.isna(mom.loc[1, "trips_change_pct"]) and pd.isna(mom.loc[1, "revenue_change_pct"])
    assert mom.loc[2, "trips_change_pct"] == 50.0
    assert mom.loc[2, "revenue_change_pct"] == -50.0
    assert data.biggest_trip_swing(mom) == ("2025-03", 50.0)


def test_quarantine_reasons_ignores_blank_codes_and_spaces(tmp_path):
    pd.DataFrame({"reason_code": ["A", "A| B", None, "B|"], "records": [5, 3, 7, 2]}).to_csv(
        tmp_path / "quarantine_reasons.csv", index=False)
    qr = data.quarantine_reasons(tmp_path)
    assert dict(zip(qr["reason"], qr["records"])) == {"A": 8, "B": 5}
    assert "nan" not in set(qr["reason"])


def test_rank_zones_rejects_a_bad_top():
    import pytest
    z = data.zone_table()
    for bad in (0, -1, 2.5, True, None):
        with pytest.raises(ValueError):
            data.rank_zones(z, top=bad)
    assert len(data.rank_zones(z, top=500)) == len(z)
    import numpy as np
    assert len(data.rank_zones(z, top=np.int64(3))) == 3


def test_half_of_trips_caption():
    h = pd.DataFrame({"hour": [0, 1, 2], "avg_trips_per_day": [1.0, 8.0, 1.0]})
    assert data.half_of_trips_caption(h) == "1 hour (1:00) carries half of all trips."
    h2 = pd.DataFrame({"hour": [9, 3, 5], "avg_trips_per_day": [4.0, 4.0, 2.0]})
    assert data.half_of_trips_caption(h2) == "2 busiest hours (3:00, 9:00) carry half of all trips."
    assert data.half_of_trips_caption(h.assign(avg_trips_per_day=0.0)) == ""
    assert data.half_of_trips_caption(h.head(0)) == ""
    assert "busiest hours (" in data.half_of_trips_caption(data.hourly_profile())


def test_weekday_profile_rejects_non_iso_weekdays(tmp_path):
    # dayofweek-style numbering (0 = Sunday) must not be read as ISO: 0 used to become "Sun" by
    # wrapping around the list, which shifted every other day by one without any error.
    w = data.load("by_weekday").copy()
    w["iso_weekday"] = w["iso_weekday"] - 1
    w.to_csv(tmp_path / "by_weekday.csv", index=False)
    with pytest.raises(ValueError, match=r"iso_weekday \[0\]"):
        data.weekday_profile(tmp_path)


def test_zone_concentration_and_peak_hours_reject_a_bad_count():
    z = data.zone_table()
    hours = data.hourly_profile()
    for bad in (0, -1, 2.5, True):
        with pytest.raises(ValueError, match="top must be"):
            data.zone_concentration(z, bad)
        with pytest.raises(ValueError, match="n must be"):
            data.peak_hours(hours, bad)
    assert data.peak_hours(hours, 1) == [18]


def test_month_range_checks_and_orders_its_bounds():
    m = data.load("by_month")
    # Reversed bounds give the same months instead of an empty table.
    assert list(data.month_range(m, "2025-05", "2025-03")["month"]) == ["2025-03", "2025-04", "2025-05"]
    # "2025-3" compared as text sorts after "2025-12", which used to pick the wrong months.
    for bad in ("2025-3", "2025-13", "March", 202503):
        with pytest.raises(ValueError, match="YYYY-MM"):
            data.month_range(m, bad, "2025-12")


def test_zone_table_counts_a_zone_once_when_its_name_is_listed_twice(tmp_path):
    pd.DataFrame({"zone_id": [1, 2], "trips": [10, 5]}).to_csv(tmp_path / "by_zone.csv", index=False)
    pd.DataFrame({"zone_id": [1, 1, 2], "zone": ["Newark", "Newark Airport", "Jamaica Bay"]}).to_csv(
        tmp_path / "zones_chart_data.csv", index=False)
    z = data.zone_table(tmp_path)
    assert len(z) == 2
    assert z["trips"].sum() == 15
    assert z.loc[z["zone_id"] == 1, "zone"].item() == "Newark"


def test_rank_zones_refuses_an_unknown_column():
    z = data.zone_table()
    with pytest.raises(ValueError, match="by must be one of"):
        data.rank_zones(z, by="revenue")
    assert data.rank_zones(z, by="charges", top=1)["zone_id"].item() == data.rank_zones(z, by="charges", top=3)["zone_id"].iloc[0]


def test_rank_zones_breaks_ties_by_zone_id():
    z = data.zone_table().sample(frac=1, random_state=7)  # shuffled
    ranked = data.rank_zones(z, by="hospital_booked_trips", top=5)  # all zero: a full tie
    assert ranked["zone_id"].tolist() == sorted(data.zone_table()["zone_id"])[:5]
    assert data.rank_zones(z, top=5)["zone_id"].tolist() == data.rank_zones(data.zone_table(), top=5)["zone_id"].tolist()


def test_missing_report_names_the_file_and_the_fix(tmp_path):
    with pytest.raises(FileNotFoundError, match=r"by_zone\.csv is missing; run `python run.py`"):
        data.load("by_zone", tmp_path)


def test_quarantine_reasons_counts_a_blank_record_count_as_zero(tmp_path):
    pd.DataFrame({"reason_code": ["A", "B", "A|B"], "records": [4, None, 1]}).to_csv(
        tmp_path / "quarantine_reasons.csv", index=False)
    qr = data.quarantine_reasons(tmp_path)
    assert dict(zip(qr["reason"], qr["records"])) == {"A": 5, "B": 1}


def test_month_over_month_never_shows_minus_zero():
    import numpy as np
    m = data.month_over_month(pd.DataFrame(
        {"month": ["2025-01", "2025-02"], "trips": [100000, 99999], "revenue_with_charges": [10.0, 9.9999]}))
    for col in ("trips_change_pct", "revenue_change_pct"):
        assert m[col].iloc[1] == 0.0 and not np.signbit(m[col].iloc[1])
    assert m["trips_change_pct"].isna().iloc[0]


def test_quarantine_by_month_adds_up_two_files_for_one_month(tmp_path):
    pd.DataFrame({
        "file": ["yellow_tripdata_2025-02.parquet", "yellow_tripdata_2025-01.parquet",
                 "green_tripdata_2025-01.parquet"],
        "rows_in": [10, 30, 10], "rows_loaded": [9, 24, 6], "rows_quarantined": [1, 6, 4],
    }).to_csv(tmp_path / "quality_counts.csv", index=False)
    qm = data.quarantine_by_month(tmp_path)
    assert qm["month"].tolist() == ["2025-01", "2025-02"]
    assert qm.loc[0, ["rows_in", "rows_loaded", "rows_quarantined"]].tolist() == [40, 30, 10]
    assert qm["quarantine_pct"].tolist() == [25.0, 10.0]


def test_an_empty_report_names_the_file_and_the_fix(tmp_path):
    (tmp_path / "by_month.csv").write_text("")
    with pytest.raises(ValueError, match=r"by_month\.csv is empty; run `python run.py` again"):
        data.load("by_month", tmp_path)
    # a header with no rows is not empty: it loads as an empty table
    (tmp_path / "by_month.csv").write_text("month,trips\n")
    assert data.load("by_month", tmp_path).empty


def test_hourly_profile_has_every_hour_and_rejects_bad_ones(tmp_path):
    pd.DataFrame({"bucket": [3, 0, 23], "trips": [5.0, 10.0, 2.5]}).to_csv(
        tmp_path / "hour_chart_data.csv", index=False)
    h = data.hourly_profile(tmp_path)
    assert h["hour"].tolist() == list(range(24))
    assert h.loc[[0, 1, 3, 23], "avg_trips_per_day"].tolist() == [10.0, 0.0, 5.0, 2.5]
    assert data.peak_hours(h, 2) == [0, 3]
    pd.DataFrame({"bucket": [0, 24], "trips": [1.0, 1.0]}).to_csv(tmp_path / "hour_chart_data.csv", index=False)
    with pytest.raises(ValueError, match=r"hour \[24\]; expected 0 to 23"):
        data.hourly_profile(tmp_path)
    # the committed table already has all 24 hours and comes out unchanged
    real = data.hourly_profile()
    assert len(real) == 24 and (real["avg_trips_per_day"] > 0).all()


def test_weekday_profile_keeps_a_day_with_no_trips(tmp_path):
    pd.DataFrame({"iso_weekday": [1, 3, 2, 4, 5, 6], "trips": [10, 30, 20, 40, 50, 60],
                  "average_metered_fare": [12.0, 13.0, 14.0, 15.0, 16.0, 17.0]}).to_csv(
        tmp_path / "by_weekday.csv", index=False)
    w = data.weekday_profile(tmp_path)
    assert w["weekday"].tolist() == data.WEEKDAYS
    assert w["trips"].tolist() == [10, 20, 30, 40, 50, 60, 0]
    assert pd.isna(w.loc[6, "average_metered_fare"]) and w.loc[6, "share_of_trips"] == 0.0
    assert data.busiest_weekday(w) == "Sat"


@pytest.mark.parametrize("buckets, message", [
    ([0, None], r"blank hour"),
    ([0, 3.5], r"hour \['3.5'\]; expected whole numbers"),
    ([0, "x"], r"hour \['x'\]; expected whole numbers"),
    ([0, 7, 7], r"lists hour \[7\] more than once"),
])
def test_hourly_profile_names_a_blank_fractional_or_repeated_hour(tmp_path, buckets, message):
    pd.DataFrame({"bucket": buckets, "trips": [1.0] * len(buckets)}).to_csv(
        tmp_path / "hour_chart_data.csv", index=False)
    with pytest.raises(ValueError, match=message):
        data.hourly_profile(tmp_path)


def test_hourly_profile_reads_hours_written_as_decimals(tmp_path):
    # a table written by pandas with a blank elsewhere stores hours as 0.0, 1.0...; those are whole hours
    pd.DataFrame({"bucket": [0.0, 1.0], "trips": [2.0, 4.0]}).to_csv(tmp_path / "hour_chart_data.csv", index=False)
    h = data.hourly_profile(tmp_path)
    assert h.loc[[0, 1], "avg_trips_per_day"].tolist() == [2.0, 4.0]


def test_weekday_profile_names_a_blank_or_repeated_day(tmp_path):
    w = data.load("by_weekday").copy()
    twice = pd.concat([w, w.head(1)])  # Monday listed twice, as two runs appended to one file would
    twice.to_csv(tmp_path / "by_weekday.csv", index=False)
    with pytest.raises(ValueError, match=r"lists iso_weekday \[1\] more than once"):
        data.weekday_profile(tmp_path)
    w.loc[0, "iso_weekday"] = None
    w.to_csv(tmp_path / "by_weekday.csv", index=False)
    with pytest.raises(ValueError, match=r"by_weekday.csv has a blank iso_weekday"):
        data.weekday_profile(tmp_path)


def test_worst_quarantine_month_is_none_when_nothing_was_quarantined():
    qm = pd.DataFrame({"month": ["2025-01", "2025-02"], "quarantine_pct": [0.0, 0.0]})
    assert data.worst_quarantine_month(qm) is None
    qm.loc[1, "quarantine_pct"] = 0.1
    assert data.worst_quarantine_month(qm) == ("2025-02", 0.1)


def test_top_quarantine_reason_is_none_when_no_record_was_quarantined(tmp_path):
    (tmp_path / "quarantine_reasons.csv").write_text("reason_code,records\nINVALID_ZONE,0\nNULL_DATETIME,0\n")
    qr = data.quarantine_reasons(tmp_path)
    assert list(qr["records"]) == [0, 0]
    assert data.top_quarantine_reason(qr) is None


def test_peak_hours_leaves_out_hours_without_trips(tmp_path):
    (tmp_path / "hour_chart_data.csv").write_text("bucket,trips\n18,40.0\n9,12.5\n")
    hours = data.hourly_profile(tmp_path)
    assert len(hours) == 24
    assert data.peak_hours(hours, 3) == [18, 9]
    (tmp_path / "hour_chart_data.csv").write_text("bucket,trips\n")
    assert data.peak_hours(data.hourly_profile(tmp_path), 3) == []


def test_accepted_summary_matches_the_published_totals():
    acc = data.accepted_summary()
    assert acc == {"rows_in": 48722602, "rows_loaded": 35759618, "rows_quarantined": 12962984,
                   "quarantined_pct": 26.6}
    # the accepted rows are the trips the zone table adds up to
    assert acc["rows_loaded"] == data.zone_table()["trips"].sum()


def test_accepted_summary_of_an_empty_table_is_zero(tmp_path):
    (tmp_path / "quality_counts.csv").write_text("file,sha256,rows_in,rows_loaded,rows_quarantined\n")
    assert data.accepted_summary(tmp_path)["quarantined_pct"] == 0.0


def test_accepted_summary_counts_a_file_without_a_month_in_its_name(tmp_path):
    pd.DataFrame({
        "file": ["yellow_tripdata_2025-01.parquet", "yellow_tripdata_extra.parquet"],
        "rows_in": [30, 10], "rows_loaded": [24, 6], "rows_quarantined": [6, 4],
    }).to_csv(tmp_path / "quality_counts.csv", index=False)
    assert data.accepted_summary(tmp_path) == {"rows_in": 40, "rows_loaded": 30, "rows_quarantined": 10,
                                               "quarantined_pct": 25.0}
    # the monthly chart still has one bar per month only
    assert data.quarantine_by_month(tmp_path)["month"].tolist() == ["2025-01"]


def test_month_over_month_skips_a_gap_in_the_months():
    mom = data.month_over_month(pd.DataFrame({
        "month": ["2025-04", "2025-01", "2025-02", "2025-12", "2026-01"],
        "trips": [200, 100, 110, 300, 330],
        "revenue_with_charges": [20.0, 10.0, 11.0, 30.0, 33.0]}))
    change = dict(zip(mom["month"], mom["trips_change_pct"]))
    assert change["2025-02"] == 10.0
    assert pd.isna(change["2025-04"]), "March is missing, so April has no month-over-month change"
    assert pd.isna(change["2025-12"])
    assert change["2026-01"] == 10.0, "December to January is one month"
    assert data.biggest_trip_swing(mom) == ("2025-02", 10.0)
