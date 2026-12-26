"""FleetSense Team No 9 dashboard. Run: streamlit run dashboard/app.py"""
import importlib
import sys
from pathlib import Path
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
import data
importlib.reload(data)  # pick up data.py changes when Streamlit keeps the old module cached

st.set_page_config(page_title="FleetSense, Team 9", layout="wide")
st.title("FleetSense: NYC yellow-taxi demand and revenue (2025)")
acc = data.accepted_summary()
st.warning(
    f"Accepted records only: {acc['rows_loaded']:,} of {acc['rows_in']:,} source rows "
    f"({acc['quarantined_pct']:.1f}% quarantined, mostly missing money fields). "
    "This is not total city demand. Booking channel is unknown for every TLC record, so hospital vs street-hail "
    "counts cannot be reported from this data; the unknown column below is the whole total."
)

z = data.zone_table()
months = data.load("by_month")
hours = data.hourly_profile()

with st.sidebar:
    st.header("Filters")
    all_months = sorted(months["month"].tolist())
    start, end = st.select_slider("Month range (calendar 2025)", options=all_months, value=(all_months[0], all_months[-1]))
    options = {f"{r.zone} ({r.zone_id})": int(r.zone_id) for r in z.sort_values("zone").itertuples()}
    chosen = st.multiselect("Pickup zones (empty = all)", list(options))
    metric = st.selectbox("Rank zones by", ["trips", "revenue_with_charges", "revenue_without_charges", "charges"])
    top = st.slider("Rows", 5, 50, 20)
    st.caption("Zone and month filters apply to the tables they sit next to. A zone x month cross filter needs trip-level data, which is not committed.")

ids = [options[c] for c in chosen]
zf = data.filter_zones(z, ids)

st.subheader("Revenue view (CR-1): with vs without tolls and surcharges")
c1, c2, c3, c4 = st.columns(4)
c1.metric("Accepted trips", f"{int(zf['trips'].sum()):,}")
c2.metric("Revenue with charges", f"${zf['revenue_with_charges'].sum():,.2f}")
c3.metric("Revenue without charges", f"${zf['revenue_without_charges'].sum():,.2f}")
c4.metric("Tolls and surcharges", f"${zf['charges'].sum():,.2f}")
st.caption("Passenger charges incl. recorded tips and tax; cash tips are absent. Not net operator revenue. "
           "Charges = tolls + extra + improvement + congestion + airport + CBD fee; mta_tax stays in.")

m1, m2 = st.columns(2)
m1.metric("Share of trips in the 10 busiest zones", f"{data.zone_concentration(z, 10):.1%}")
m2.metric("Busiest pickup hours", ", ".join(f"{h}:00" for h in data.peak_hours(hours, 3)) or "no trips")

st.subheader("Zone ranked table")
ranked = data.rank_zones(zf, by=metric, top=top)
st.dataframe(ranked, width="stretch", hide_index=True)
st.download_button("Download this table as CSV", data.zones_to_csv(ranked, int(z["trips"].sum())),
                   file_name="fleetsense_zone_ranking.csv", mime="text/csv")
st.caption("Split check, booked + street + unknown = trips in every zone: "
           + ("passes" if data.channel_split_ok(z) else "FAILS")
           + ". CR-1 identity (with - without = charges): " + ("passes." if data.cr1_ok(z) else "FAILS."))

st.subheader("Hourly demand profile")
st.bar_chart(hours.set_index("hour")["avg_trips_per_day"])
st.caption("Average accepted trips per calendar day by pickup hour, all zones, full year. "
           + data.half_of_trips_caption(hours))

st.subheader("Weekday profile")
wk = data.weekday_profile()
busiest = data.busiest_weekday(wk)
st.caption((f"Busiest weekday: {busiest}. " if busiest else "") + "Accepted trips by pickup weekday.")
# Streamlit sorts a text axis alphabetically (Fri, Mon, Sat, ...), so number the days to keep Mon..Sun.
st.bar_chart(wk.assign(day=wk["iso_weekday"].astype(str) + " " + wk["weekday"]).set_index("day")["trips"])

st.subheader("Month-over-month change")
mom = data.month_over_month(months)
swing = data.biggest_trip_swing(mom)
if swing:
    st.caption(f"Largest swing in accepted trips: {swing[0]} ({swing[1]:+.1f}% vs the month before).")
st.dataframe(mom, width="stretch", hide_index=True)

st.subheader("Quarantine by month")
qm = data.quarantine_by_month()
worst = data.worst_quarantine_month(qm)
if worst:
    st.caption(f"Highest share of source rows quarantined: {worst[0]} ({worst[1]:.1f}%).")
st.bar_chart(qm.set_index("month")["quarantine_pct"])
st.dataframe(qm, width="stretch", hide_index=True)

st.subheader("Why records were quarantined")
qr = data.quarantine_reasons()
top_reason = data.top_quarantine_reason(qr)
if top_reason:
    st.caption(f"Most common reason: {top_reason[0]} ({top_reason[1] * 100:.1f}% of quarantined records). "
               "A record with two reasons counts under each, so shares add up to more than 100%.")
st.bar_chart(qr.set_index("reason")["records"])
st.dataframe(qr, width="stretch", hide_index=True)

st.subheader("Monthly view")
mf = data.month_range(months, start, end)
st.line_chart(mf.set_index("month")[["revenue_with_charges", "revenue_without_charges"]])
st.dataframe(mf[["month", "trips", "revenue_with_charges", "revenue_without_charges", "charges"]],
             width="stretch", hide_index=True)
