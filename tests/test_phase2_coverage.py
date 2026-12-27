"""verify_coverage and data_digest: the checks that guard Phase 2 inputs (no DuckDB needed)."""
from datetime import datetime
from pathlib import Path

import pytest

from phase2.features import data_digest, verify_coverage


def parts(*stems):
    return [Path(f'{s}.parquet') for s in stems]


def test_coverage_crosses_a_year_boundary():
    verify_coverage(parts('2025-11', '2025-12', '2026-01'), datetime(2025, 11, 1), datetime(2026, 2, 1))


@pytest.mark.parametrize('stems', [
    ('2025-11', '2026-01'),             # December missing
    ('2025-12', '2025-11', '2026-01'),  # out of order
    ('2025-11', '2025-12'),             # January missing at the end
    ('2025-11', '2025-12', '2026-01', '2026-01'),  # a month twice
])
def test_coverage_refuses_partitions_that_do_not_match(stems):
    with pytest.raises(ValueError, match='every monthly Parquet partition'):
        verify_coverage(parts(*stems), datetime(2025, 11, 1), datetime(2026, 2, 1))


@pytest.mark.parametrize('start, end', [
    (datetime(2025, 3, 1), datetime(2025, 3, 1)),   # empty range
    (datetime(2025, 4, 1), datetime(2025, 3, 1)),   # reversed
    (datetime(2025, 3, 2), datetime(2025, 4, 1)),   # not the first of a month
    (datetime(2025, 3, 1, 1), datetime(2025, 4, 1)),
])
def test_coverage_range_must_be_whole_months(start, end):
    with pytest.raises(ValueError, match='month-aligned'):
        verify_coverage(parts('2025-03'), start, end)


def test_data_digest_changes_with_content_and_name(tmp_path):
    a, b = tmp_path / 'a.parquet', tmp_path / 'b.parquet'
    a.write_bytes(b'x' * (3 << 20))  # more than one read block
    b.write_bytes(b'y')
    first = data_digest([a, b])
    assert first == data_digest([a, b]), 'same files, same digest'
    assert first != data_digest([b, a]), 'order is part of the digest'
    b.write_bytes(b'z')
    assert first != data_digest([a, b]), 'one changed byte changes the digest'
    c = tmp_path / 'c.parquet'
    c.write_bytes(b'z')
    assert data_digest([a, b]) != data_digest([a, c]), 'a renamed file changes the digest'
