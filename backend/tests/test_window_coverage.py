"""Tests for window coverage and for dropping unproven drops in partial windows (pure logic)."""

from datetime import UTC, datetime
from typing import NamedTuple

import pytest

from app.services.anomalies import window_coverage, without_unproven_drops


def at(minute: int, second: float = 0) -> datetime:
    whole = int(second)
    microseconds = round((second - whole) * 1_000_000)
    return datetime(2026, 3, 1, 10, minute, whole, microseconds, tzinfo=UTC)


class FakeAnomaly(NamedTuple):
    window_start: datetime
    score: float


def test_a_window_inside_the_log_is_fully_covered() -> None:
    assert window_coverage(at(5), 60, at(0), at(29, 59)) == 1.0


def test_a_stub_window_at_the_end_is_barely_covered() -> None:
    coverage = window_coverage(at(30), 60, at(0), at(30, 0.5))

    assert coverage == pytest.approx(0.5 / 60)


def test_a_nearly_full_last_window_is_almost_fully_covered() -> None:
    coverage = window_coverage(at(29), 60, at(0), at(29, 59.4))

    assert coverage == pytest.approx(59.4 / 60)


def test_a_half_covered_first_window_has_coverage_one_half() -> None:
    assert window_coverage(at(0), 60, at(0, 30), at(10)) == 0.5


def test_naive_and_aware_timestamps_give_the_same_coverage() -> None:
    naive_first = datetime(2026, 3, 1, 10, 0, 30)
    naive_last = datetime(2026, 3, 1, 10, 10)

    assert window_coverage(at(0), 60, naive_first, naive_last) == 0.5


def test_a_window_outside_the_log_has_no_coverage() -> None:
    assert window_coverage(at(40), 60, at(0), at(30)) == 0.0


def test_a_drop_in_a_stub_window_is_removed() -> None:
    found = [FakeAnomaly(at(30), -9.0)]

    assert without_unproven_drops(found, 60, at(0), at(30, 0.5)) == []


def test_a_rise_in_a_stub_window_is_kept() -> None:
    found = [FakeAnomaly(at(30), 9.0)]

    assert without_unproven_drops(found, 60, at(0), at(30, 0.5)) == found


def test_a_drop_in_a_well_covered_window_is_kept() -> None:
    found = [FakeAnomaly(at(10), -9.0)]

    assert without_unproven_drops(found, 60, at(0), at(30, 0.5)) == found


def test_the_minimum_coverage_can_be_changed() -> None:
    found = [FakeAnomaly(at(0), -9.0)]  # the first window is covered exactly 50 %

    assert without_unproven_drops(found, 60, at(0, 30), at(10), min_coverage=0.5) == found
    assert without_unproven_drops(found, 60, at(0, 30), at(10), min_coverage=0.6) == []
