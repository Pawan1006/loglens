"""Tests for the time-window counting."""

from datetime import UTC, datetime

import pytest

from app.features import windows
from app.features.windows import (
    Observation,
    TooManyWindowsError,
    build_windows,
    floor_to_window,
)


def at(minute: int, second: int = 0, micro: int = 0) -> datetime:
    """A moment on 2026-03-01, between 10:00 and 10:59 UTC."""
    return datetime(2026, 3, 1, 10, minute, second, micro, tzinfo=UTC)


def seen(
    minute: int,
    second: int = 0,
    service: str = "api",
    level: str = "INFO",
    trace_id: str | None = None,
) -> Observation:
    return Observation(at(minute, second), service, level, trace_id)


# --- Which window does a moment belong to? ---


@pytest.mark.parametrize(
    ("moment", "window_seconds", "expected"),
    [
        (at(5, 37, 123456), 60, at(5)),
        (at(5, 0, 0), 60, at(5)),  # exactly on the boundary: the new window
        (at(4, 59, 999999), 60, at(4)),  # one microsecond before: the old window
        (at(5, 37), 300, at(5)),
        (at(7, 37), 300, at(5)),
        (at(0, 7), 5, at(0, 5)),
    ],
)
def test_a_moment_belongs_to_the_window_that_started_before_it(
    moment: datetime, window_seconds: int, expected: datetime
) -> None:
    assert floor_to_window(moment, window_seconds) == expected


def test_a_time_without_a_timezone_is_refused() -> None:
    with pytest.raises(ValueError, match="timezone"):
        floor_to_window(datetime(2026, 3, 1, 10, 5), 60)


@pytest.mark.parametrize("window_seconds", [0, -1, 3601])
def test_the_window_size_must_be_in_range(window_seconds: int) -> None:
    with pytest.raises(ValueError, match="window_seconds"):
        build_windows([], window_seconds)


# --- Counting ---


def test_levels_are_counted_as_errors_and_warnings() -> None:
    levels = ["INFO", "ERROR", "CRITICAL", "WARNING", "UNKNOWN"]

    result = build_windows([seen(5, 10 + i, level=level) for i, level in enumerate(levels)], 60)

    assert len(result) == 1
    assert result[0].entry_count == 5
    assert result[0].error_count == 2  # ERROR and CRITICAL
    assert result[0].warning_count == 1


def test_a_trace_is_counted_once_and_missing_traces_are_ignored() -> None:
    entries = [
        seen(5, 1, trace_id="a"),
        seen(5, 2, trace_id="a"),
        seen(5, 3, trace_id="b"),
        seen(5, 4, trace_id=None),
    ]

    result = build_windows(entries, 60)

    assert result[0].entry_count == 4
    assert result[0].trace_count == 2


def test_services_and_windows_are_counted_separately() -> None:
    entries = [
        seen(5, 10),
        seen(5, 50, level="ERROR"),
        seen(5, 20, service="db"),
        seen(6, 10),
    ]

    result = build_windows(entries, 60)

    summary = {(w.service, w.window_start.minute): (w.entry_count, w.error_count) for w in result}
    assert summary == {
        ("api", 5): (2, 1),
        ("api", 6): (1, 0),
        ("db", 5): (1, 0),
        ("db", 6): (0, 0),  # db was silent in minute 6
    }


# --- Empty windows ---


def test_empty_windows_in_the_middle_are_filled_with_zeros() -> None:
    result = build_windows([seen(0, 30), seen(3, 30)], 60)

    assert [w.window_start.minute for w in result] == [0, 1, 2, 3]
    assert [w.entry_count for w in result] == [1, 0, 0, 1]
    silent = result[1]
    assert (silent.error_count, silent.warning_count, silent.trace_count) == (0, 0, 0)


def test_a_service_that_goes_silent_gets_zeros_until_the_end() -> None:
    entries = [seen(minute, 10) for minute in range(4)] + [seen(0, 20, service="db")]

    result = build_windows(entries, 60)

    db_rows = [w for w in result if w.service == "db"]
    assert [w.window_start.minute for w in db_rows] == [0, 1, 2, 3]
    assert [w.entry_count for w in db_rows] == [1, 0, 0, 0]
    assert len(result) == 8


def test_no_observations_give_no_windows() -> None:
    assert build_windows([], 60) == []


# --- The shape of the result ---


def test_rows_are_sorted_by_service_then_time() -> None:
    entries = [seen(5, service="db"), seen(5, service="api"), seen(6, service="api")]

    result = build_windows(entries, 60)

    assert [(w.service, w.window_start.minute) for w in result] == [
        ("api", 5),
        ("api", 6),
        ("db", 5),
        ("db", 6),
    ]


def test_every_row_records_the_window_size() -> None:
    result = build_windows([seen(0, 5), seen(0, 40)], 30)

    assert [w.window_start.second for w in result] == [0, 30]
    assert all(w.window_seconds == 30 for w in result)


def test_too_many_windows_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(windows, "MAX_WINDOW_ROWS", 5)

    with pytest.raises(TooManyWindowsError, match="larger window"):
        build_windows([seen(0), seen(9)], 60)  # 10 windows for one service
