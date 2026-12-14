"""Tests for the helpers that judge LogLens against an answer key."""

from datetime import UTC, datetime, timedelta

from app.evaluation.real_metrics import (
    parse_time,
    ranges_overlap,
    score,
    snap_to_window,
    windows_with_alerts,
)

START = datetime(2005, 6, 3, 15, 0, tzinfo=UTC)
STARTS = [START + timedelta(seconds=60 * n) for n in range(10)]  # 15:00 .. 15:09


def test_a_time_without_a_zone_is_taken_as_utc() -> None:
    assert parse_time("2005-06-03T15:43:00") == datetime(2005, 6, 3, 15, 43, tzinfo=UTC)
    assert parse_time("2005-06-03T15:43:00Z") == datetime(2005, 6, 3, 15, 43, tzinfo=UTC)


def test_a_one_minute_window_matches_its_own_alert_minute() -> None:
    found = windows_with_alerts(STARTS, 60, {"2005-06-03T15:03"})

    assert found == {STARTS[3]}


def test_a_five_minute_window_matches_an_alert_inside_it() -> None:
    starts = [START, START + timedelta(minutes=5)]

    assert windows_with_alerts(starts, 300, {"2005-06-03T15:07"}) == {starts[1]}


def test_an_alert_outside_every_window_matches_nothing() -> None:
    assert windows_with_alerts(STARTS, 60, {"2005-06-03T16:30"}) == set()


def test_a_moment_snaps_to_the_window_that_holds_it() -> None:
    inside = START + timedelta(seconds=125)

    assert snap_to_window(STARTS, 60, inside) == STARTS[2]


def test_a_moment_in_a_gap_snaps_to_nothing() -> None:
    assert snap_to_window(STARTS, 60, START - timedelta(seconds=1)) is None
    assert snap_to_window(STARTS, 60, START + timedelta(minutes=30)) is None


def test_score_counts_hits_and_computes_precision_recall_and_f1() -> None:
    result = score({1, 2, 3, 4}, {3, 4, 5, 6, 7, 8})

    assert (result["hits"], result["flagged"], result["true"]) == (2, 4, 6)
    assert result["precision"] == 0.5
    assert result["recall"] == 1 / 3
    assert abs(result["f1"] - 0.4) < 1e-9


def test_score_says_none_when_nothing_was_flagged() -> None:
    result = score(set(), {1, 2})

    assert result["precision"] is None
    assert result["recall"] == 0.0
    assert result["f1"] is None


def test_ranges_overlap_only_when_they_share_a_moment() -> None:
    one = (START, START + timedelta(minutes=2))

    assert ranges_overlap(*one, START + timedelta(minutes=1), START + timedelta(minutes=3))
    assert not ranges_overlap(*one, START + timedelta(minutes=3), START + timedelta(minutes=4))
