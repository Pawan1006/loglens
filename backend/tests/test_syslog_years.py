"""Tests for the year of syslog timestamps, which the log lines do not contain."""

from datetime import UTC, datetime

from app.parsing.normalize import make_context, parse_timestamp


def years_of(reference: datetime, lines: list[str]) -> list[int | None]:
    """Parse the lines of ONE file, in order, and return the year of each."""
    context = make_context("UTC", reference)
    results = [parse_timestamp(line, context) for line in lines]
    return [result.year if result else None for result in results]


def test_a_file_that_runs_past_the_upload_day_is_not_split_across_two_years() -> None:
    # The SSH log from the real-data test: Dec 10 to Dec 17, uploaded on Dec 14.
    reference = datetime(2026, 12, 14, 6, 0, tzinfo=UTC)
    lines = ["Dec 10 06:55:46", "Dec 15 00:00:10", "Dec 16 09:00:00", "Dec 17 23:59:59"]

    assert years_of(reference, lines) == [2026, 2026, 2026, 2026]


def test_a_file_that_crosses_new_year_gets_two_years_in_the_right_order() -> None:
    reference = datetime(2026, 1, 15, tzinfo=UTC)
    lines = ["Dec 30 23:59:00", "Dec 31 12:00:00", "Jan  1 00:01:00", "Jan  2 10:00:00"]

    assert years_of(reference, lines) == [2025, 2025, 2026, 2026]


def test_a_late_line_from_the_year_before_does_not_move_the_file_to_that_year() -> None:
    reference = datetime(2026, 1, 15, tzinfo=UTC)
    lines = ["Jan 10 08:00:00", "Jan 11 08:00:00", "Dec 31 23:00:00", "Jan 12 08:00:00"]

    assert years_of(reference, lines) == [2026, 2026, 2025, 2026]


def test_a_first_line_in_the_future_belongs_to_the_year_before() -> None:
    reference = datetime(2026, 1, 15, tzinfo=UTC)

    assert years_of(reference, ["Dec 31 12:00:00"]) == [2025]


def test_each_context_starts_fresh() -> None:
    reference = datetime(2026, 1, 15, tzinfo=UTC)

    assert years_of(reference, ["Dec 31 12:00:00"]) == [2025]
    assert years_of(reference, ["Jan 10 12:00:00"]) == [2026]  # not influenced by the file above


def test_the_29th_of_february_needs_a_leap_year() -> None:
    assert years_of(datetime(2026, 3, 1, tzinfo=UTC), ["Feb 29 10:00:00"]) == [None]
    assert years_of(datetime(2028, 3, 1, tzinfo=UTC), ["Feb 29 10:00:00"]) == [2028]


def test_an_impossible_date_is_rejected() -> None:
    assert years_of(datetime(2026, 3, 1, tzinfo=UTC), ["Feb 31 10:00:00"]) == [None]
