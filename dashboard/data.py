"""Data layer for the FleetSense dashboard. Reads committed aggregate CSVs only (no trip-level data).

All numbers describe ACCEPTED records (35,759,618 of 48,722,602 source rows; 26.6% quarantined).
Booking channel is 'unknown' for every TLC record, so hospital vs street counts are not reportable.
"""
import numbers
import re
from pathlib import Path
import pandas as pd

REPORTS = Path(__file__).resolve().parents[1] / "reports"
MONEY = ["revenue_with_charges", "revenue_without_charges", "charges"]


def load(name, reports=REPORTS):
    """Read reports/<name>.csv. A missing file says which one and how to make it, instead of a bare
    FileNotFoundError from deep inside pandas."""
    path = Path(reports) / f"{name}.csv"
    if not path.is_file():
        raise FileNotFoundError(f"{path} is missing; run `python run.py` (and `python analyse.py` "
                                "for the *_chart_data files) to build the reports")
    # A run stopped halfway can leave an empty file, which pandas reports only as "No columns to
    # parse from file"; name the file and the fix instead.
    try:
        return pd.read_csv(path)
    except pd.errors.EmptyDataError:
        raise ValueError(f"{path} is empty; run `python run.py` again to rebuild the reports") from None


def zone_table(reports=REPORTS):
    """Zone aggregates with names. Zones without a name row keep their id as the label.
    A zone listed twice in the names file would duplicate its row in the merge and count its trips
    and revenue twice, so only the first name per zone is kept."""
    z = load("by_zone", reports)
    names = load("zones_chart_data", reports)[["zone_id", "zone"]].drop_duplicates("zone_id")
    z = z.merge(names, on="zone_id", how="left")
    z["zone"] = z["zone"].fillna("Zone " + z["zone_id"].astype(str))
    return z


def filter_zones(z, zone_ids=None):
    return z if not zone_ids else z[z["zone_id"].isin(zone_ids)]


def _count(value, name):
    """Check that a row count is a whole number of at least 1 (not a bool, float or negative)."""
    if isinstance(value, bool) or not isinstance(value, numbers.Integral) or value < 1:
        raise ValueError(f"{name} must be a whole number of at least 1")


RANKABLE = ["trips", "hospital_booked_trips", "street_hail_trips", "unknown_channel_trips", *MONEY]


def rank_zones(z, by="trips", top=20, ascending=False):
    """The `top` zones ranked by `by`, numbered from 1. `top` must be a whole number of at least 1:
    pandas reads head(-1) as "all but the last row", so top=-1 used to return 261 zones."""
    _count(top, "top")
    if by not in RANKABLE:
        raise ValueError(f"by must be one of {', '.join(RANKABLE)} (got {by!r})")
    cols = ["zone_id", "zone", "trips", "hospital_booked_trips", "street_hail_trips",
            "unknown_channel_trips", "revenue_with_charges", "revenue_without_charges", "charges"]
    # Zones that tie on `by` (every zone has 0 hospital-booked trips) are ordered by zone id, so the
    # ranking and its CSV come out the same on every run instead of in whatever order the sort left them.
    out = (z.sort_values([by, "zone_id"], ascending=[ascending, True], kind="mergesort")
           .head(top)[cols].reset_index(drop=True))
    out.insert(0, "rank", out.index + 1)
    return out


def channel_split_ok(z):
    """Client rule: booked + street (+ unknown) must equal total trips in every zone."""
    diff = z["trips"] - z["hospital_booked_trips"] - z["street_hail_trips"] - z["unknown_channel_trips"]
    return bool((diff == 0).all())


def cr1_ok(z):
    """With charges minus without charges must equal charges, to the cent, per zone."""
    d = (z["revenue_with_charges"] - z["revenue_without_charges"] - z["charges"]).round(2)
    return bool((d == 0).all())


MONTH_RE = r"\d{4}-(0[1-9]|1[0-2])"


def month_range(m, start, end):
    """Months from `start` to `end` inclusive, both written YYYY-MM. Months compare as text, so
    "2025-3" used to sort after "2025-12" and return the wrong months without an error; it is now
    refused. Bounds given the wrong way round are swapped instead of returning nothing."""
    for name, value in (("start", start), ("end", end)):
        if not isinstance(value, str) or not re.fullmatch(MONTH_RE, value):
            raise ValueError(f"{name} must be a month written YYYY-MM, e.g. 2025-03 (got {value!r})")
    if start > end:
        start, end = end, start
    return m[(m["month"] >= start) & (m["month"] <= end)]


def _check_buckets(values, file, column, lo, hi, meaning):
    """Check that a bucket column holds whole numbers from lo to hi, each at most once.

    A blank cell stopped the page with "cannot convert float NaN to integer", a fraction such as 3.5
    was cut to 3 without a word, and a repeated bucket stopped it with pandas' "cannot reindex on an
    axis with duplicate labels". Each now gets a message that names the file, the column and the fix.
    """
    if values.isna().any():
        raise ValueError(f"{file} has a blank {column}; rebuild the reports with `python run.py` "
                         "and `python analyse.py`")
    nums = pd.to_numeric(values, errors="coerce")
    if nums.isna().any() or (nums % 1 != 0).any():
        odd = sorted({str(v) for v, n in zip(values, nums) if pd.isna(n) or n % 1 != 0})
        raise ValueError(f"{file} has {column} {odd}; expected whole numbers")
    bad = sorted({int(x) for x in nums if not lo <= x <= hi})
    if bad:
        raise ValueError(f"{file} has {column} {bad}; expected {meaning}")
    repeated = sorted({int(x) for x in nums[nums.duplicated()]})
    if repeated:
        raise ValueError(f"{file} lists {column} {repeated} more than once; expected one row each")
    return nums.astype(int)


def hourly_profile(reports=REPORTS):
    """Average accepted trips per calendar day by pickup hour (all zones, full year), one row for each
    hour 0 to 23. An hour with no trips has no row in the chart data; it used to be missing from the
    chart and the table, and now shows as 0. An hour outside 0..23, a blank, a fraction or a repeated
    hour means the table is wrong, and the message says which."""
    h = load("hour_chart_data", reports).rename(columns={"bucket": "hour", "trips": "avg_trips_per_day"})
    h["hour"] = _check_buckets(h["hour"], "hour_chart_data.csv", "hour", 0, 23, "0 to 23")
    out = (h.set_index("hour").reindex(range(24), fill_value=0.0).rename_axis("hour").reset_index()
           [["hour", "avg_trips_per_day"]])
    # A header-only file gives an object column; make it numeric so sorting and nlargest work.
    out["avg_trips_per_day"] = out["avg_trips_per_day"].astype(float)
    return out


def zone_concentration(z, top=10):
    """Share of accepted trips that start in the `top` busiest pickup zones (0 to 1).
    `top` must be at least 1: nlargest(0) or nlargest(-1) is empty, which read as a share of 0%."""
    _count(top, "top")
    total = z["trips"].sum()
    if total == 0:
        return 0.0
    return float(z.nlargest(top, "trips")["trips"].sum() / total)


def revenue_per_trip(z):
    """Zone table with revenue_per_trip (with charges) and share_of_trips. Zones with no trips get 0."""
    out = z.copy()
    trips = out["trips"].where(out["trips"] > 0)
    out["revenue_per_trip"] = (out["revenue_with_charges"] / trips).fillna(0.0).round(2)
    total = out["trips"].sum()
    out["share_of_trips"] = (out["trips"] / total).round(6) if total else 0.0
    return out


def peak_hours(hours, n=3):
    """The n busiest pickup hours as a list of hour numbers, busiest first. `n` must be at least 1:
    n=0 gave an empty list, and the dashboard metric then showed a blank value."""
    _count(n, "n")
    # hourly_profile fills hours without trips with 0, so with fewer than n busy hours (or none at
    # all) nlargest padded the list with empty hours and the dashboard named 0:00, 1:00, 2:00 as
    # the busiest. Only hours that have trips count.
    busy = hours[hours["avg_trips_per_day"] > 0]
    return [int(h) for h in busy.nlargest(n, "avg_trips_per_day")["hour"]]


def hours_covering_share(hours, share=0.5):
    """Fewest busiest pickup hours whose trips add up to at least `share` of all trips (0 to 1).

    Returns a list of hour numbers, busiest first. Empty when there are no trips.
    """
    if not 0 < share <= 1:
        raise ValueError("share must be in (0, 1]")
    total = hours["avg_trips_per_day"].sum()
    if total <= 0:
        return []
    ordered = hours.sort_values("avg_trips_per_day", ascending=False)
    running = ordered["avg_trips_per_day"].cumsum() / total
    n = int((running < share - 1e-12).sum()) + 1
    return [int(h) for h in ordered["hour"].head(n)]


def half_of_trips_caption(hours):
    """Sentence naming the fewest pickup hours that carry half of all trips, in clock order, e.g.
    "6 busiest hours (14:00, 15:00, ...) carry half of all trips." Empty string when there are no
    trips, so the dashboard does not print "0 busiest hours () carry half of all trips"."""
    half = hours_covering_share(hours, 0.5)
    if not half:
        return ""
    one = len(half) == 1
    clock = ", ".join(f"{h}:00" for h in sorted(half))
    return f"{len(half)} {'hour' if one else 'busiest hours'} ({clock}) {'carries' if one else 'carry'} half of all trips."


WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def weekday_profile(reports=REPORTS):
    """Accepted trips by pickup weekday (ISO 1=Mon..7=Sun) with name, share of trips and average fare,
    one row for each of the seven days."""
    w = load("by_weekday", reports)[["iso_weekday", "trips", "average_metered_fare"]].copy()
    w = w.sort_values("iso_weekday").reset_index(drop=True)
    # ISO weekdays run 1..7. A 0 (Sunday in DuckDB's dayofweek) used to come out as WEEKDAYS[-1]
    # and an 8 as an IndexError; a blank or repeated day stopped the page with a pandas error. Say
    # what is wrong with the table instead.
    w["iso_weekday"] = _check_buckets(w["iso_weekday"], "by_weekday.csv", "iso_weekday", 1, 7,
                                      "1 (Mon) to 7 (Sun)")
    # A weekday with no trips has no row; it used to drop out of the chart (Mon..Sat with no Sun),
    # so give it a row with 0 trips and no average fare.
    w = (w.set_index("iso_weekday").reindex(range(1, 8)).rename_axis("iso_weekday").reset_index()
         .fillna({"trips": 0}))
    w["trips"] = w["trips"].astype(int)
    w["weekday"] = w["iso_weekday"].map(lambda i: WEEKDAYS[int(i) - 1])
    total = w["trips"].sum()
    w["share_of_trips"] = (w["trips"] / total).round(6) if total else 0.0
    return w[["iso_weekday", "weekday", "trips", "share_of_trips", "average_metered_fare"]]


def busiest_weekday(w):
    """Name of the weekday with the most accepted trips, or None if the table is empty or has no trips
    (like biggest_trip_swing and worst_quarantine_month, so the caller can leave the caption out)."""
    if w.empty or w["trips"].sum() <= 0:
        return None
    return str(w.loc[w["trips"].idxmax(), "weekday"])


def month_over_month(months):
    """Month table with percent change in trips and revenue_with_charges against the previous month.
    The first month has no previous month, so its change is NaN, and so does a month whose previous
    calendar month is missing from the table. A change from a month with zero
    trips (or zero revenue) has no meaningful percent either, so it is NaN too, not inf."""
    m = months.sort_values("month")[["month", "trips", "revenue_with_charges"]].reset_index(drop=True)
    # With a month missing from the table (2025-03 not loaded), April used to be compared with
    # February and shown as a month-over-month change. Only the calendar month just before counts.
    ym = m["month"].astype(str).str.extract(r"^(\d{4})-(\d{2})$").astype(float)
    index = ym[0] * 12 + ym[1]
    follows = index - index.shift(1) == 1
    for col, out in (("trips", "trips_change_pct"), ("revenue_with_charges", "revenue_change_pct")):
        prev = m[col].shift(1).where(follows)
        # A tiny drop rounds to -0.0, which the table and the caption showed as "-0.0%"; make it 0.0.
        m[out] = ((m[col] / prev.where(prev != 0) - 1) * 100).round(1) + 0.0
    return m


def biggest_trip_swing(mom):
    """(month, change in percent) of the largest absolute month-over-month change in trips."""
    valid = mom.dropna(subset=["trips_change_pct"])
    if valid.empty:
        return None
    row = valid.loc[valid["trips_change_pct"].abs().idxmax()]
    return str(row["month"]), float(row["trips_change_pct"])


QUALITY_COUNTS = ("rows_in", "rows_loaded", "rows_quarantined")


def _quality_counts(reports=REPORTS):
    """quality_counts.csv with its three row counts as whole numbers (a blank cell counts as 0)."""
    q = load("quality_counts", reports).copy()
    # A header-only file reads these columns as text (object), and the rounding in
    # quarantine_by_month then failed on the pinned pandas with "Expected numeric dtype, got object".
    for c in QUALITY_COUNTS:
        q[c] = pd.to_numeric(q[c], errors="coerce").fillna(0).astype("int64")
    return q


def quarantine_by_month(reports=REPORTS):
    """Quarantine rate per source file (one file per month) from quality_counts.csv.
    Returns month (YYYY-MM), rows_in, rows_loaded, rows_quarantined and quarantine_pct
    (0.0 for a month with no rows), one row per month."""
    q = _quality_counts(reports)
    q["month"] = q["file"].str.extract(r"(\d{4}-\d{2})", expand=False)
    # Two files for one month (a re-downloaded copy, or another trip type added later) used to give
    # the month two rows, so the chart showed two bars with one label. Their counts are added up.
    counts = list(QUALITY_COUNTS)
    q = (q.dropna(subset=["month"]).groupby("month", as_index=False)[counts].sum()
         .sort_values("month").reset_index(drop=True))
    # A file with no rows (rows_in = 0) has nothing quarantined: report 0.0, not inf or NaN,
    # so worst_quarantine_month and the chart are not thrown off by an empty month.
    rows_in = q["rows_in"].where(q["rows_in"] > 0)
    q["quarantine_pct"] = (q["rows_quarantined"] / rows_in * 100).fillna(0.0).round(1)
    return q[["month", "rows_in", "rows_loaded", "rows_quarantined", "quarantine_pct"]]


def accepted_summary(reports=REPORTS):
    """Source rows read, loaded and quarantined over all files, with the quarantined share in percent
    (one decimal), from quality_counts.csv. The dashboard banner used to have these numbers typed in,
    so a rebuild on other months would have kept showing the 2025 totals. Every file counts, also one
    whose name has no YYYY-MM (the monthly chart leaves that one out, but the totals did too, so the
    banner showed fewer source rows than were read)."""
    q = _quality_counts(reports)
    rows_in, loaded, bad = (int(q[c].sum()) for c in ("rows_in", "rows_loaded", "rows_quarantined"))
    return {"rows_in": rows_in, "rows_loaded": loaded, "rows_quarantined": bad,
            "quarantined_pct": round(bad / rows_in * 100, 1) if rows_in else 0.0}


def worst_quarantine_month(qm):
    """(month, percent) of the month with the highest quarantine rate, or None if the table is empty
    or no month has a quarantined row. With every month at 0.0%, idxmax picked the first month and
    the dashboard named it as the "highest share quarantined" at 0.0%."""
    if qm.empty or not (qm["quarantine_pct"] > 0).any():
        return None
    row = qm.loc[qm["quarantine_pct"].idxmax()]
    return str(row["month"]), float(row["quarantine_pct"])


def quarantine_reasons(reports=REPORTS):
    """Quarantined records per single reason. The CSV holds combined codes joined by '|', and a record
    with two reasons counts once under each, so the per-reason counts add up to more than the total.
    Returns reason, records and share_of_quarantined, sorted by records (largest first)."""
    r = load("quarantine_reasons", reports)
    total = r["records"].sum()
    rows = {}
    for code, n in zip(r["reason_code"], r["records"]):
        # A blank code (empty cell, read as NaN) used to show up as a reason called "nan", and
        # "A| B" counted " B" apart from "B". Strip each part and skip empty ones.
        parts = [] if pd.isna(code) else [p.strip() for p in str(code).split("|")]
        # A blank record count (an empty cell) used to stop the page with "cannot convert float NaN
        # to integer"; it counts as 0.
        count = 0 if pd.isna(n) else int(n)
        for reason in filter(None, parts):
            rows[reason] = rows.get(reason, 0) + count
    out = pd.DataFrame({"reason": list(rows), "records": list(rows.values())})
    out["share_of_quarantined"] = (out["records"] / total).round(4) if total else 0.0
    return out.sort_values("records", ascending=False).reset_index(drop=True)


def top_quarantine_reason(qr):
    """(reason, share of quarantined records) for the most common single reason, or None if the
    table is empty or every reason has 0 records (a caption naming a reason with 0.0% of the
    quarantined records says nothing true)."""
    if qr.empty or not (qr["records"] > 0).any():
        return None
    row = qr.loc[qr["records"].idxmax()]
    return str(row["reason"]), float(row["share_of_quarantined"])


def zones_to_csv(ranked, total_trips=None):
    """CSV text of a ranked zone table for download. When total_trips is given and the table has a
    'trips' column, a share_of_all_trips_pct column is added (percent of ALL accepted trips, not of
    the rows shown). Returns a header-only CSV for an empty table."""
    out = ranked.copy()
    if total_trips and "trips" in out.columns:
        out["share_of_all_trips_pct"] = (out["trips"] / total_trips * 100).round(2)
    return out.to_csv(index=False)
