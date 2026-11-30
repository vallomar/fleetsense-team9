"""Data layer for the FleetSense dashboard. Reads committed aggregate CSVs only (no trip-level data).

All numbers describe ACCEPTED records (35,759,618 of 48,722,602 source rows; 26.6% quarantined).
Booking channel is 'unknown' for every TLC record, so hospital vs street counts are not reportable.
"""
from pathlib import Path
import pandas as pd

REPORTS = Path(__file__).resolve().parents[1] / "reports"
MONEY = ["revenue_with_charges", "revenue_without_charges", "charges"]


def load(name, reports=REPORTS):
    return pd.read_csv(Path(reports) / f"{name}.csv")


def zone_table(reports=REPORTS):
    """Zone aggregates with names. Zones without a name row keep their id as the label."""
    z = load("by_zone", reports)
    names = load("zones_chart_data", reports)[["zone_id", "zone"]]
    z = z.merge(names, on="zone_id", how="left")
    z["zone"] = z["zone"].fillna("Zone " + z["zone_id"].astype(str))
    return z


def filter_zones(z, zone_ids=None):
    return z if not zone_ids else z[z["zone_id"].isin(zone_ids)]


def rank_zones(z, by="trips", top=20, ascending=False):
    cols = ["zone_id", "zone", "trips", "hospital_booked_trips", "street_hail_trips",
            "unknown_channel_trips", "revenue_with_charges", "revenue_without_charges", "charges"]
    out = z.sort_values(by, ascending=ascending).head(top)[cols].reset_index(drop=True)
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


def month_range(m, start, end):
    return m[(m["month"] >= start) & (m["month"] <= end)]


def hourly_profile(reports=REPORTS):
    """Average accepted trips per calendar day by pickup hour (all zones, full year)."""
    return load("hour_chart_data", reports).rename(columns={"bucket": "hour", "trips": "avg_trips_per_day"})
