"""Tests for the adapter (simple objects stand in for database rows)."""

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

from app.explain.adapter import format_time, hypotheses_input, incident_input
from app.explain.generate import explain_incident

SIGNALS = [
    {"signal": "trace_first", "value": 0.88, "weight": 0.5, "contribution": 0.44, "detail": ""},
]


def make_incident(**changes: object) -> SimpleNamespace:
    values = {
        "severity": "medium",
        "start_time": datetime(2026, 3, 1, 10, 15, 3, tzinfo=UTC),
        "end_time": datetime(2026, 3, 1, 10, 21, 59, tzinfo=UTC),
        "evidence": {
            "services": [{"service": "orders-api", "anomalies": 4, "problem_entries": 30}],
            "clusters": [],
            "traces": {"traces_with_problems": 34},
        },
    }
    values.update(changes)
    return SimpleNamespace(**values)


def make_hypothesis(rank: int, service: str, **changes: object) -> SimpleNamespace:
    values = {
        "rank": rank,
        "root_cause_service": service,
        "score": 0.9,
        "confidence": "high",
        "evidence": SIGNALS,
    }
    values.update(changes)
    return SimpleNamespace(**values)


def test_a_utc_time_is_formatted_to_the_minute() -> None:
    assert format_time(datetime(2026, 3, 1, 10, 15, 59, tzinfo=UTC)) == "2026-03-01 10:15"


def test_a_time_without_a_zone_is_taken_as_utc() -> None:
    assert format_time(datetime(2026, 3, 1, 10, 15)) == "2026-03-01 10:15"


def test_a_time_in_another_zone_is_converted_to_utc() -> None:
    india = timezone(timedelta(hours=5, minutes=30))

    assert format_time(datetime(2026, 3, 1, 15, 45, tzinfo=india)) == "2026-03-01 10:15"


def test_the_incident_fields_are_copied() -> None:
    result = incident_input(make_incident())

    assert result["start"] == "2026-03-01 10:15"
    assert result["end"] == "2026-03-01 10:21"
    assert result["severity"] == "medium"
    assert result["services"][0]["service"] == "orders-api"
    assert result["traces"] == {"traces_with_problems": 34}


def test_missing_evidence_gives_empty_defaults() -> None:
    result = incident_input(make_incident(evidence=None))

    assert result["services"] == []
    assert result["clusters"] == []
    assert result["traces"] == {}


def test_hypotheses_are_renamed_and_ordered_by_rank() -> None:
    rows = [make_hypothesis(2, "api-gateway", score=0.5), make_hypothesis(1, "orders-api")]

    result = hypotheses_input(rows)

    assert [item["service"] for item in result] == ["orders-api", "api-gateway"]
    assert set(result[0]) == {"rank", "service", "score", "confidence", "signals"}
    assert result[0]["signals"] == SIGNALS


def test_a_hypothesis_without_evidence_gets_no_signals() -> None:
    result = hypotheses_input([make_hypothesis(1, "orders-api", evidence=None)])

    assert result[0]["signals"] == []


def test_the_adapter_output_goes_through_the_explanation_code() -> None:
    incident = incident_input(make_incident())
    hypotheses = hypotheses_input([make_hypothesis(1, "orders-api")])

    result = explain_incident(incident, hypotheses)

    assert result.source == "rules"
    assert result.explanation.top_service == "orders-api"
    assert "2026-03-01 10:15" in result.explanation.summary
