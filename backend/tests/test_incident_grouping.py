"""Tests for grouping anomalies into incidents (pure logic, no database)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.correlation.grouping import (
    AnomalyPoint,
    group_anomalies,
    highest_severity,
    make_title,
    services_in_order,
)

T0 = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
THREE_MINUTES = timedelta(minutes=3)


def point(
    minute: int, service: str = "api", severity: str = "low", *, length: int = 1, id: int = 1
) -> AnomalyPoint:
    """An anomaly that starts `minute` minutes after T0 and lasts `length` minutes."""
    start = T0 + timedelta(minutes=minute)
    return AnomalyPoint(id, service, start, start + timedelta(minutes=length), severity)


def ids(groups: list[list[AnomalyPoint]]) -> list[list[int]]:
    return [[p.id for p in group] for group in groups]


def test_no_anomalies_give_no_groups() -> None:
    assert group_anomalies([], THREE_MINUTES) == []


def test_one_anomaly_gives_one_group() -> None:
    assert ids(group_anomalies([point(0)], THREE_MINUTES)) == [[1]]


def test_anomalies_with_a_small_gap_share_a_group() -> None:
    points = [point(0, id=1), point(3, id=2)]  # the first ends at minute 1: a gap of 2 minutes

    assert ids(group_anomalies(points, THREE_MINUTES)) == [[1, 2]]


def test_anomalies_far_apart_form_separate_groups() -> None:
    points = [point(0, id=1), point(2, id=2), point(30, id=3)]

    assert ids(group_anomalies(points, THREE_MINUTES)) == [[1, 2], [3]]


def test_a_gap_exactly_at_the_limit_still_joins() -> None:
    points = [point(0, id=1), point(4, id=2)]  # the first ends at minute 1: a gap of 3 minutes

    assert ids(group_anomalies(points, THREE_MINUTES)) == [[1, 2]]


def test_the_group_end_is_the_latest_end() -> None:
    # B lies inside A. If B's earlier end replaced A's end, C would look 9 minutes away.
    points = [
        point(0, length=10, id=1),
        point(1, length=1, id=2),
        point(11, length=1, id=3),
    ]

    assert ids(group_anomalies(points, timedelta(minutes=1))) == [[1, 2, 3]]


def test_input_order_does_not_matter() -> None:
    points = [point(30, id=3), point(0, id=1), point(2, id=2)]

    assert ids(group_anomalies(points, THREE_MINUTES)) == [[1, 2], [3]]


def test_a_negative_gap_is_rejected() -> None:
    with pytest.raises(ValueError, match="max_gap"):
        group_anomalies([point(0)], timedelta(minutes=-1))


def test_the_highest_severity_wins() -> None:
    assert highest_severity([point(0, severity="low"), point(1, severity="high")]) == "high"
    assert highest_severity([point(0, severity="medium"), point(1, severity="low")]) == "medium"
    assert highest_severity([point(0, severity="strange")]) == "low"
    assert highest_severity([]) == "low"


def test_services_are_listed_in_the_order_they_first_appear() -> None:
    points = [point(0, "db"), point(1, "api"), point(2, "db")]

    assert services_in_order(points) == ["db", "api"]


def test_the_title_names_services_and_times() -> None:
    title = make_title(["db", "api"], T0 + timedelta(minutes=5), T0 + timedelta(minutes=7))

    assert title == "Anomalies in db, api (2026-03-01 10:05 to 2026-03-01 10:07 UTC)"


def test_the_title_shortens_a_long_list_of_services() -> None:
    title = make_title(["a", "b", "c", "d", "e"], T0, T0 + timedelta(minutes=1))

    assert title.startswith("Anomalies in a, b, c and 2 more (")


def test_the_title_has_a_length_limit() -> None:
    title = make_title(["x" * 300], T0, T0 + timedelta(minutes=1))

    assert len(title) == 200
