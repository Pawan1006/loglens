"""Tests for building the evidence of an incident (pure logic, no database)."""

from datetime import UTC, datetime, timedelta, timezone

from app.correlation.evidence import (
    ClusterCount,
    ClusterInfo,
    Evidence,
    ProblemCount,
    build_evidence,
    iso_utc,
    share_of,
)
from app.correlation.grouping import AnomalyPoint

T0 = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
SETTINGS = {"window_seconds": 60, "cluster_margin_windows": 1, "min_cluster_share": 0.5}

ANOMALIES = [
    AnomalyPoint(1, "db", T0 + timedelta(minutes=5), T0 + timedelta(minutes=6), "high"),
    AnomalyPoint(2, "api", T0 + timedelta(minutes=6), T0 + timedelta(minutes=7), "low"),
    AnomalyPoint(3, "api", T0 + timedelta(minutes=7), T0 + timedelta(minutes=8), "low"),
]


def at(minute: int, second: int = 0) -> datetime:
    return T0 + timedelta(minutes=minute, seconds=second)


PROBLEMS = [
    ProblemCount("db", 3, at(5, 10)),
    ProblemCount("api", 5, at(6, 2)),
    ProblemCount("gateway", 2, at(4, 50)),  # problem entries, but no anomaly
]
INFOS = [
    ClusterInfo(1, "Timeout", 10),  # 9 of 10 entries inside: belongs
    ClusterInfo(2, "Noise", 10),  # 2 of 10 inside: spread over the log, does not belong
    ClusterInfo(3, "Quiet", 4),  # nothing inside
    ClusterInfo(4, "Half", 4),  # exactly half inside: belongs
]
COUNTS = [
    ClusterCount(1, "db", 6, at(5, 10)),
    ClusterCount(1, "api", 3, at(6, 5)),
    ClusterCount(2, "db", 2, at(5, 30)),
    ClusterCount(4, "api", 2, at(6, 40)),
]


def make(
    problems: list[ProblemCount] = PROBLEMS,
    counts: list[ClusterCount] = COUNTS,
    infos: list[ClusterInfo] = INFOS,
) -> Evidence:
    return build_evidence(ANOMALIES, problems, counts, infos, at(4), at(9), SETTINGS)


def test_services_are_ordered_by_their_earliest_sign_of_trouble() -> None:
    rows = make().data["services"]

    assert [row["service"] for row in rows] == ["gateway", "db", "api"]
    gateway, db, api = rows
    assert gateway == {
        "service": "gateway",
        "first_anomaly": None,
        "anomalies": 0,
        "first_problem": "2026-03-01T10:04:50.000Z",
        "problem_entries": 2,
    }
    assert db["first_anomaly"] == "2026-03-01T10:05:00.000Z"
    assert db["first_problem"] == "2026-03-01T10:05:10.000Z"
    assert api["anomalies"] == 2
    assert api["first_anomaly"] == "2026-03-01T10:06:00.000Z"
    assert api["problem_entries"] == 5


def test_only_clusters_with_enough_entries_inside_belong() -> None:
    evidence = make()

    assert evidence.cluster_ids == [1, 4]  # not "Noise" (0.2) and not "Quiet" (nothing inside)
    timeout, half = evidence.data["clusters"]
    assert timeout["text"] == "Timeout"
    assert timeout["size"] == 10
    assert timeout["entries_in_window"] == 9
    assert timeout["share"] == 0.9
    assert timeout["first_seen"] == "2026-03-01T10:05:10.000Z"
    assert [item["service"] for item in timeout["services"]] == ["db", "api"]  # first seen first
    assert half["share"] == 0.5  # the limit itself belongs


def test_the_settings_and_the_window_are_recorded() -> None:
    data = make().data

    assert data["settings"] == SETTINGS
    assert data["window"] == {
        "start": "2026-03-01T10:04:00.000Z",
        "end": "2026-03-01T10:09:00.000Z",
    }


def test_an_incident_without_entries_or_clusters_still_has_its_services() -> None:
    evidence = make(problems=[], counts=[], infos=[])

    assert [row["service"] for row in evidence.data["services"]] == ["db", "api"]
    assert evidence.data["services"][0]["first_problem"] is None
    assert evidence.data["services"][0]["problem_entries"] == 0
    assert evidence.data["clusters"] == []
    assert evidence.cluster_ids == []


def test_times_are_written_in_utc_with_milliseconds() -> None:
    india = timezone(timedelta(hours=5, minutes=30))

    assert iso_utc(at(5)) == "2026-03-01T10:05:00.000Z"
    assert iso_utc(datetime(2026, 3, 1, 10, 5)) == "2026-03-01T10:05:00.000Z"  # no zone: UTC
    assert iso_utc(datetime(2026, 3, 1, 15, 35, tzinfo=india)) == "2026-03-01T10:05:00.000Z"


def test_the_share_of_an_empty_cluster_is_zero() -> None:
    assert share_of(3, 4) == 0.75
    assert share_of(0, 0) == 0.0
