"""Tests for how log lines are written to files."""

from datetime import UTC, datetime

from generate import format_plain_line, format_timestamp


def make_entry(level: str) -> dict:
    """Helper: one pipeline log entry with the given level."""
    return {
        "timestamp": datetime(2026, 3, 1, 10, 0, 3, 482000, tzinfo=UTC),
        "level": level,
        "service": "ingest.Parser",
        "thread": "worker-2",
        "message": "Parsed 10 records, 2 rejected (job=1000)",
    }


def test_plain_text_line_layout() -> None:
    line = format_plain_line(make_entry("INFO"))

    expected = (
        "2026-03-01 10:00:03,482 INFO    [worker-2] ingest.Parser - "
        "Parsed 10 records, 2 rejected (job=1000)"
    )
    assert line == expected


def test_plain_text_calls_warnings_warning() -> None:
    line = format_plain_line(make_entry("WARN"))

    assert " WARNING [worker-2] " in line


def test_json_timestamps_end_with_z() -> None:
    moment = datetime(2026, 3, 1, 10, 0, 3, 482000, tzinfo=UTC)

    assert format_timestamp(moment) == "2026-03-01T10:00:03.482Z"
