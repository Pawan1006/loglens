"""Tests for judging pipeline results against answer keys (pure logic)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.evaluation.metrics import (
    FoundIncident,
    Outcome,
    ensure_split_allowed,
    format_report,
    judge,
    problems,
    summarize,
    tally,
)

T0 = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
KEY = {
    "start": "2026-03-01T10:10:00.000Z",
    "end": "2026-03-01T10:15:00.000Z",
    "root_cause_service": "db",
}


def at(minute: int) -> datetime:
    return T0 + timedelta(minutes=minute)


def found(
    start: int, end: int, ranking: tuple[str, ...] = ("db", "api"), confidence: str = "high"
) -> FoundIncident:
    return FoundIncident(at(start), at(end), list(ranking), confidence)


def judge_one(incidents: list[FoundIncident], status: str = "completed") -> Outcome:
    return judge("log", "db_timeout", KEY, status, incidents)


def test_an_incident_that_overlaps_the_key_window_is_detected() -> None:
    outcome = judge_one([found(11, 13)])

    assert outcome.detected is True
    assert outcome.incidents == 1
    assert outcome.false_incidents == 0
    assert outcome.fragments == 0
    assert outcome.rank == 1
    assert outcome.confidence == "high"


def test_an_incident_outside_the_key_window_is_a_miss_and_a_false_incident() -> None:
    outcome = judge_one([found(20, 22)])

    assert outcome.detected is False
    assert outcome.false_incidents == 1
    assert outcome.rank is None
    assert outcome.confidence is None


def test_a_healthy_log_with_an_incident_has_only_false_incidents() -> None:
    outcome = judge("log", "normal_baseline", None, "completed", [found(11, 13)])

    assert outcome.has_incident is False
    assert outcome.incidents == 1
    assert outcome.false_incidents == 1
    assert outcome.detected is False


def test_a_healthy_log_without_incidents_is_clean() -> None:
    outcome = judge("log", "normal_baseline", None, "completed", [])

    assert (outcome.incidents, outcome.false_incidents, outcome.detected) == (0, 0, False)


@pytest.mark.parametrize(
    ("ranking", "expected"),
    [(("db", "api"), 1), (("api", "web", "db"), 3), (("api", "web"), None)],
)
def test_the_rank_of_the_true_root_cause(ranking: tuple[str, ...], expected: int | None) -> None:
    outcome = judge_one([found(11, 13, ranking=ranking)])

    assert outcome.rank == expected


def test_the_incident_with_the_largest_overlap_is_judged() -> None:
    small = found(9, 11, ranking=("db", "api"))  # overlaps the key window by 1 minute
    large = found(12, 14, ranking=("api", "db"))  # overlaps it by 2 minutes

    outcome = judge_one([small, large])

    assert outcome.rank == 2  # judged on the large one
    assert outcome.fragments == 1
    assert outcome.false_incidents == 0


def test_a_failed_job_counts_as_an_error() -> None:
    outcome = judge_one([], status="failed")

    assert outcome.status == "failed"
    assert outcome.detected is False
    assert tally([outcome])["errors"] == 1


def test_the_tally_counts_each_measure() -> None:
    outcomes = [
        judge_one([found(11, 13)]),  # detected, rank 1
        judge_one([found(11, 13, ranking=("api", "web", "db"))]),  # detected, rank 3
        judge_one([]),  # missed
        judge_one([], status="failed"),  # error
    ]

    assert tally(outcomes) == {
        "logs": 4,
        "errors": 1,
        "detected": 2,
        "top1": 1,
        "top3": 2,
        "logs_with_incidents": 2,
        "false_incidents": 0,
        "fragments": 0,
    }


def test_summaries_are_grouped_by_scenario_and_confidence() -> None:
    outcomes = [
        judge("a1", "db_timeout", KEY, "completed", [found(11, 13, confidence="high")]),
        judge("a2", "db_timeout", KEY, "completed", [found(11, 13, ("api", "db"), "medium")]),
        judge("b1", "bad_deploy", KEY, "completed", [found(11, 13, confidence="low")]),
        judge("h1", "normal_baseline", None, "completed", [found(20, 22)]),
    ]

    summary = summarize(outcomes)

    db = summary["incident_logs"]["db_timeout"]
    assert (db["logs"], db["detected"], db["top1"], db["top3"]) == (2, 2, 1, 2)
    assert summary["incident_logs"]["bad_deploy"]["logs"] == 1
    assert summary["incident_logs"]["all"]["logs"] == 3
    healthy = summary["healthy_logs"]["normal_baseline"]
    assert (healthy["logs"], healthy["logs_with_incidents"], healthy["false_incidents"]) == (
        1,
        1,
        1,
    )
    assert summary["confidence"] == {
        "high": {"logs": 1, "right": 1},
        "medium": {"logs": 1, "right": 0},
        "low": {"logs": 1, "right": 1},
    }


def test_the_problem_list_says_what_went_wrong() -> None:
    outcomes = [
        judge("log1", "db_timeout", KEY, "completed", [found(11, 13)]),  # perfect
        judge(
            "log2", "db_timeout", KEY, "completed", [found(11, 13, ("api", "web", "db"), "medium")]
        ),
        judge("log3", "db_timeout", KEY, "completed", []),
        judge("log4", "normal_baseline", None, "completed", [found(11, 13)]),
    ]

    assert problems(outcomes) == [
        ("log2", "true root cause ranked #3 (confidence medium)"),
        ("log3", "missed: no incident overlaps the answer key's window"),
        ("log4", "false alarm: 1 incident(s) on a healthy log"),
    ]


def test_the_report_shows_counts_not_percentages() -> None:
    outcomes = [judge(f"b{i}", "bad_deploy", KEY, "completed", [found(11, 13)]) for i in range(3)]
    outcomes.append(judge("h", "normal_baseline", None, "completed", []))

    report = format_report(outcomes, "dev")

    assert report.startswith("Split: dev, datasets: 4")
    assert "bad_deploy" in report
    assert "3/3" in report
    assert "0/1" in report  # the healthy log had no incident
    assert "%" not in report
    assert "Nothing went wrong." in report


@pytest.mark.parametrize(
    ("split", "confirmed", "already_run"),
    [("dev", False, False), ("dev", True, True), ("test", True, False)],
)
def test_these_runs_are_allowed(split: str, confirmed: bool, already_run: bool) -> None:
    ensure_split_allowed(split, confirmed, already_run)


@pytest.mark.parametrize(
    ("confirmed", "already_run", "reason"),
    [(False, False, "confirm"), (True, True, "already")],
)
def test_the_test_split_needs_confirmation_and_runs_once(
    confirmed: bool, already_run: bool, reason: str
) -> None:
    with pytest.raises(ValueError, match=reason):
        ensure_split_allowed("test", confirmed, already_run)
