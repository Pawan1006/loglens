"""Tests for ranking the services of an incident (pure logic, no database)."""

from datetime import UTC, datetime
from typing import Any

import pytest

from app.ranking.scoring import (
    Candidate,
    Signal,
    confidence_of,
    describe,
    has_trace_evidence,
    onset_value,
    rank_candidates,
)

START = datetime(2026, 3, 1, 10, 5, tzinfo=UTC)


def cluster(service: str, first_seen: str) -> dict[str, Any]:
    """A cluster that one service logged, first seen at a time of day such as '10:05:06'."""
    item = {"service": service, "entries": 5, "first_seen": f"2026-03-01T{first_seen}.000Z"}
    return {"services": [item]}


SERVICES = [
    {"service": "api-gateway", "anomalies": 2},
    {"service": "orders-api", "anomalies": 2},
    {"service": "postgres-proxy", "anomalies": 3},
    {"service": "payments", "anomalies": 0},  # background noise: no anomaly
]
CLUSTERS = [
    cluster("api-gateway", "10:04:50"),  # already there before the incident started
    cluster("orders-api", "10:05:06"),
    cluster("postgres-proxy", "10:05:00"),
    cluster("payments", "10:04:50"),  # also before the incident
]
TRACES = {
    "traces_with_problems": 10,
    "traces_across_services": 8,
    "first_service": [
        {"service": "postgres-proxy", "traces": 8},
        {"service": "payments", "traces": 2},
    ],
    "hops": [],
    "truncated": False,
}
NO_TRACES = {
    "traces_with_problems": 0,
    "traces_across_services": 0,
    "first_service": [],
    "hops": [],
    "truncated": False,
}


def make(traces: dict = TRACES, clusters: list = CLUSTERS, services: list = SERVICES) -> dict:
    return {"services": services, "clusters": clusters, "traces": traces}


def by_service(ranked: list[Candidate]) -> dict[str, Candidate]:
    return {candidate.service: candidate for candidate in ranked}


def signal_of(candidate: Candidate, name: str) -> Signal:
    return next(signal for signal in candidate.signals if signal.name == name)


def candidates(*scores: float) -> list[Candidate]:
    return [Candidate(f"s{index}", score, []) for index, score in enumerate(scores)]


def test_the_service_with_the_strongest_evidence_comes_first() -> None:
    ranked = rank_candidates(make(), START)

    names = [candidate.service for candidate in ranked]
    assert names == ["postgres-proxy", "orders-api", "api-gateway", "payments"]
    assert [candidate.score for candidate in ranked] == pytest.approx([0.9, 0.3875, 0.2, 0.1])


def test_a_cluster_that_started_before_the_incident_gives_no_onset() -> None:
    ranked = by_service(rank_candidates(make(), START))

    gateway = signal_of(ranked["api-gateway"], "earliest_onset")
    assert gateway.value == 0.0
    assert "no new error cluster" in gateway.detail
    assert signal_of(ranked["postgres-proxy"], "earliest_onset").value == 1.0
    # 6 seconds after the earliest start: 1 / (1 + 6 / 10)
    assert signal_of(ranked["orders-api"], "earliest_onset").value == pytest.approx(0.625)


def test_the_earliest_start_is_described_plainly() -> None:
    ranked = by_service(rank_candidates(make(), START))

    earliest = signal_of(ranked["postgres-proxy"], "earliest_onset")
    assert "the earliest start in this incident" in earliest.detail
    assert "0 s after" not in earliest.detail
    # orders-api started 6 seconds after the earliest one.
    assert "6 s after the earliest one" in signal_of(ranked["orders-api"], "earliest_onset").detail


def test_without_traces_the_other_signals_share_the_weight() -> None:
    ranked = rank_candidates(make(traces=NO_TRACES), START)

    assert [candidate.service for candidate in ranked] == [
        "postgres-proxy",
        "orders-api",
        "api-gateway",
        "payments",
    ]
    assert [candidate.score for candidate in ranked] == pytest.approx([1.0, 0.775, 0.4, 0.0])
    assert [signal.name for signal in ranked[0].signals] == ["earliest_onset", "detector_flagged"]


def test_equal_scores_are_sorted_by_name() -> None:
    services = [
        {"service": "orders-api", "anomalies": 2},
        {"service": "api-gateway", "anomalies": 2},
        {"service": "payments", "anomalies": 0},
    ]

    ranked = rank_candidates(make(traces=NO_TRACES, clusters=[], services=services), START)

    assert [candidate.service for candidate in ranked] == ["api-gateway", "orders-api", "payments"]
    assert [candidate.score for candidate in ranked] == [1.0, 1.0, 0.0]


def test_the_contributions_add_up_to_the_score() -> None:
    for evidence in (make(), make(traces=NO_TRACES)):
        for candidate in rank_candidates(evidence, START):
            assert sum(signal.weight for signal in candidate.signals) == pytest.approx(1.0)
            total = sum(signal.contribution for signal in candidate.signals)
            assert total == pytest.approx(candidate.score, abs=1e-3)


def test_the_onset_value_falls_with_the_delay() -> None:
    assert onset_value(0) == 1.0
    assert onset_value(10) == pytest.approx(0.5)
    assert onset_value(90) == pytest.approx(0.1)
    assert onset_value(-5) == 1.0  # never above 1


def test_confidence_depends_on_the_gap_and_on_having_traces() -> None:
    assert confidence_of(candidates(0.9, 0.39), has_traces=True) == "high"
    assert confidence_of(candidates(0.9, 0.39), has_traces=False) == "medium"
    assert confidence_of(candidates(0.6, 0.55), has_traces=True) == "low"  # too close
    assert confidence_of(candidates(0.4, 0.1), has_traces=True) == "low"  # too weak
    assert confidence_of(candidates(0.6), has_traces=False) == "medium"
    assert confidence_of([], has_traces=True) == "low"


def test_the_trace_signal_says_how_many_requests() -> None:
    ranked = by_service(rank_candidates(make(), START))

    trace = signal_of(ranked["postgres-proxy"], "trace_first")

    assert trace.value == pytest.approx(0.8)
    assert trace.detail.startswith("8 of 10 failing requests")


def test_empty_evidence_gives_no_candidates() -> None:
    assert rank_candidates({}, START) == []
    assert has_trace_evidence({}) is False
    assert has_trace_evidence(make()) is True
    assert has_trace_evidence(make(traces=NO_TRACES)) is False


def test_the_description_is_built_from_the_evidence() -> None:
    ranked = rank_candidates(make(), START)

    first = describe(ranked[0], 1)
    second = describe(ranked[1], 2)
    bare = Candidate("x", 0.0, [Signal("detector_flagged", 0.0, 1.0, "no anomaly in this service")])

    assert first.startswith("postgres-proxy is the most likely origin of the incident: ")
    assert "8 of 10 failing requests" in first
    assert second.startswith("orders-api may have contributed to the incident: ")
    assert "the only evidence is that it logged problems" in describe(bare, 3)
