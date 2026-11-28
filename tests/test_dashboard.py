import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import pandas as pd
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
