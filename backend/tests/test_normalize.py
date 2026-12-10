"""Tests for normalizing raw records."""

import io
from datetime import UTC, datetime
from typing import Any

import pytest

from app.parsing.normalize import (
    MAX_MESSAGE_CHARS,
    make_context,
    normalize_level,
    normalize_record,
    normalize_records,
    parse_timestamp,
)
from app.parsing.records import NormalizedEntry, ParseProblem, RawRecord, make_problem
from app.parsing.text_logs import read_text

# The moment used in many tests: 2026-01-01 12:00:00 UTC.
NOON = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

REFERENCE = datetime(2026, 6, 15, tzinfo=UTC)
UTC_CONTEXT = make_context("UTC", REFERENCE)
KOLKATA_CONTEXT = make_context("Asia/Kolkata", REFERENCE)  # UTC+05:30


def entry_from(fields: dict[str, Any], line_number: int = 1) -> NormalizedEntry:
    """Normalize one record and check that it worked."""
    result = normalize_record(RawRecord(line_number, fields), UTC_CONTEXT)
    assert isinstance(result, NormalizedEntry), result
    return result


# --- Levels ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("ERROR", "ERROR"),
        ("error", "ERROR"),
        ("Warn", "WARNING"),
        ("WARNING", "WARNING"),
        ("[info]", "INFO"),
        ("Information", "INFO"),
        ("FATAL", "CRITICAL"),
        ("trace", "DEBUG"),
        ("Verbose", "DEBUG"),
        ("weird", "UNKNOWN"),
        ("", "UNKNOWN"),
        (None, "UNKNOWN"),
        (30, "UNKNOWN"),  # numbers are ambiguous between logging libraries
    ],
)
def test_level_is_mapped_to_the_standard_set(raw: Any, expected: str) -> None:
    assert normalize_level(raw) == expected


# --- Timestamps ---


@pytest.mark.parametrize(
    "value",
    [
        "2026-01-01T12:00:00Z",
        "2026-01-01 12:00:00",
        "2026-01-01T12:00:00+00:00",
        "2026-01-01 17:30:00 +05:30",
        "2026-01-01T17:30:00+0530",
        "2026-01-01T06:00:00-06:00",
        "2026-01-01T12:00:00.000000000Z",
        "2026-01-01 12:00:00,000",
        1767268800,
        1767268800.0,
        1767268800000,
        1767268800000000,
        1767268800000000000,
        "1767268800",
    ],
)
def test_many_spellings_of_the_same_moment(value: Any) -> None:
    assert parse_timestamp(value, UTC_CONTEXT) == NOON


def test_time_without_a_zone_uses_the_source_timezone() -> None:
    # 17:30 in India (UTC+05:30) is 12:00 UTC.
    assert parse_timestamp("2026-01-01 17:30:00", KOLKATA_CONTEXT) == NOON
    # A time that carries its own zone ignores the source timezone.
    assert parse_timestamp("2026-01-01T12:00:00Z", KOLKATA_CONTEXT) == NOON


@pytest.mark.parametrize("text", ["2026-01-01 12:00:00,123", "2026-01-01 12:00:00.123"])
def test_fractions_of_a_second_are_kept(text: str) -> None:
    result = parse_timestamp(text, UTC_CONTEXT)

    assert result == datetime(2026, 1, 1, 12, 0, 0, 123000, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026/01/01 12:00:00", NOON),
        ("10/Oct/2025:13:55:36 -0700", datetime(2025, 10, 10, 20, 55, 36, tzinfo=UTC)),
        ("Thu Jan  1 12:00:00 2026", NOON),
    ],
)
def test_other_known_text_formats(text: str, expected: datetime) -> None:
    assert parse_timestamp(text, UTC_CONTEXT) == expected


def test_syslog_timestamp_uses_the_year_of_the_reference_time() -> None:
    assert parse_timestamp("Jan  1 12:00:00", UTC_CONTEXT) == NOON


def test_syslog_timestamp_from_late_december_belongs_to_last_year() -> None:
    context = make_context("UTC", datetime(2026, 1, 2, tzinfo=UTC))

    result = parse_timestamp("Dec 31 23:00:00", context)

    assert result == datetime(2025, 12, 31, 23, 0, 0, tzinfo=UTC)


def test_syslog_leap_day_falls_back_to_the_leap_year() -> None:
    context = make_context("UTC", datetime(2025, 3, 1, tzinfo=UTC))  # 2025 has no Feb 29

    result = parse_timestamp("Feb 29 10:00:00", context)

    assert result == datetime(2024, 2, 29, 10, 0, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "not a time",
        "20260101120000",  # a compact date, easily mistaken for a huge epoch number
        "0000-00-00 00:00:00",
        "1970-01-01T00:00:00Z",  # epoch zero: a placeholder, not a real time
        5,
        True,
        None,
        [1],
        float("nan"),
    ],
)
def test_unusable_timestamps_give_none(value: Any) -> None:
    assert parse_timestamp(value, UTC_CONTEXT) is None


# --- Whole records ---


def test_json_style_record() -> None:
    entry = entry_from(
        {
            "@timestamp": "2026-01-01T12:00:00Z",
            "level": "error",
            "service": "api",
            "message": "boom",
            "trace_id": "abc",
            "status": 500,
            "user": {"id": 7},
        },
        line_number=3,
    )

    assert entry.line_number == 3
    assert entry.timestamp == NOON
    assert entry.level == "ERROR"
    assert entry.service == "api"
    assert entry.message == "boom"
    assert entry.trace_id == "abc"
    assert entry.extra == {"status": 500, "user_id": 7}  # the nested object was flattened


def test_alternative_field_names() -> None:
    entry = entry_from(
        {
            "time": 1767268800,
            "severity": "WARN",
            "logger": "pipeline.uploader",
            "text": "retry",
            "request_id": "r1",
        }
    )

    assert entry.timestamp == NOON
    assert entry.level == "WARNING"
    assert entry.service == "pipeline.uploader"
    assert entry.message == "retry"
    assert entry.trace_id == "r1"
    assert entry.extra is None


def test_nested_ecs_style_names() -> None:
    entry = entry_from(
        {
            "@timestamp": "2026-01-01T12:00:00Z",
            "log": {"level": "info"},
            "service": {"name": "api"},
            "message": "m",
        }
    )

    assert entry.level == "INFO"
    assert entry.service == "api"
    assert entry.extra is None


def test_missing_optional_fields_get_defaults() -> None:
    entry = entry_from({"timestamp": "2026-01-01T12:00:00Z", "message": "m"})

    assert entry.level == "UNKNOWN"
    assert entry.service == "unknown"
    assert entry.trace_id is None
    assert entry.extra is None


def test_empty_values_are_dropped() -> None:
    # CSV files have an empty value for every missing field.
    entry = entry_from(
        {"timestamp": "2026-01-01T12:00:00Z", "message": "m", "trace_id": "", "note": ""}
    )

    assert entry.trace_id is None
    assert entry.extra is None


def test_missing_message_gives_an_empty_message() -> None:
    entry = entry_from({"timestamp": "2026-01-01T12:00:00Z", "status": 5})

    assert entry.message == ""
    assert entry.extra == {"status": 5}


def test_separate_date_and_time_columns() -> None:
    entry = entry_from({"date": "2026-01-01", "time": "12:00:00", "message": "m"})

    assert entry.timestamp == NOON
    assert entry.extra is None  # both columns were used up


def test_syslog_record_keeps_host_and_pid() -> None:
    entry = entry_from(
        {
            "timestamp": "Jan  1 12:00:00",
            "host": "h1",
            "service": "app",
            "pid": "123",
            "message": "started",
        }
    )

    assert entry.timestamp == NOON
    assert entry.service == "app"
    assert entry.extra == {"host": "h1", "pid": "123"}


def test_record_without_a_timestamp_is_a_problem() -> None:
    result = normalize_record(RawRecord(7, {"message": "m"}), UTC_CONTEXT)

    assert isinstance(result, ParseProblem)
    assert result.line_number == 7
    assert result.reason == "No timestamp field found."
    assert "message" in result.raw_sample


def test_record_with_an_unreadable_timestamp_is_a_problem() -> None:
    result = normalize_record(RawRecord(4, {"timestamp": "yesterday", "message": "m"}), UTC_CONTEXT)

    assert isinstance(result, ParseProblem)
    assert result.line_number == 4
    assert "Could not understand" in result.reason


def test_very_long_values_are_cut() -> None:
    entry = entry_from(
        {
            "timestamp": "2026-01-01T12:00:00Z",
            "message": "x" * 30_000,
            "service": "s" * 300,
            "note": "n" * 1000,
        }
    )

    assert len(entry.message) == MAX_MESSAGE_CHARS
    assert len(entry.service) == 100
    assert entry.extra is not None
    assert len(entry.extra["note"]) == 500
    assert entry.extra["message_truncated"] is True


def test_too_many_extra_fields_are_cut() -> None:
    fields: dict[str, Any] = {"timestamp": "2026-01-01T12:00:00Z", "message": "m"}
    fields.update({f"k{i:02d}": i for i in range(60)})

    entry = entry_from(fields)

    assert entry.extra is not None
    assert len(entry.extra) == 51  # 50 fields plus the "extra_truncated" marker
    assert entry.extra["extra_truncated"] is True
    assert "k49" in entry.extra
    assert "k50" not in entry.extra


def test_list_values_become_text() -> None:
    entry = entry_from({"timestamp": "2026-01-01T12:00:00Z", "message": "m", "tags": ["a", "b"]})

    assert entry.extra == {"tags": '["a", "b"]'}


def test_problems_from_the_readers_are_passed_along() -> None:
    problem = make_problem(2, "bad line", "xxx")
    items = [
        RawRecord(1, {"timestamp": "2026-01-01T12:00:00Z", "message": "ok"}),
        problem,
        RawRecord(3, {"message": "no time"}),
    ]

    results = list(normalize_records(items, UTC_CONTEXT))

    assert isinstance(results[0], NormalizedEntry)
    assert results[1] is problem
    assert isinstance(results[2], ParseProblem)


def test_the_context_needs_a_timezone_aware_reference_time() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        make_context("UTC", datetime(2026, 1, 1))


def test_text_log_line_all_the_way_to_a_normalized_entry() -> None:
    text = "2026-01-01 17:30:00,123 WARN [api] trace_id=t1 slow query\n"

    results = list(normalize_records(read_text(io.StringIO(text)), KOLKATA_CONTEXT))

    entry = results[0]
    assert isinstance(entry, NormalizedEntry)
    assert entry.timestamp == datetime(2026, 1, 1, 12, 0, 0, 123000, tzinfo=UTC)
    assert entry.level == "WARNING"
    assert entry.service == "api"
    assert entry.trace_id == "t1"
    assert entry.message == "slow query"
    assert entry.extra is None
