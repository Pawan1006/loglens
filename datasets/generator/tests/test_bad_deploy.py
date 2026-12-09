"""Tests for the bad_deploy incident."""

import random
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from incidents import build_incident
from traffic import generate_logs

START = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
MINUTES = 10


def make_logs(seed: int = 1) -> list[dict]:
    """Helper: generate ten minutes of logs that contain the bad_deploy incident."""
    incident = build_incident("bad_deploy", START, MINUTES)
    rng = random.Random(seed)
    return generate_logs(rng, START, MINUTES, requests_per_second=2.0, incident=incident)


def bug_errors(entries: list[dict]) -> list[dict]:
    """Helper: the log lines caused by the bug in the new release."""
    return [e for e in entries if "Unexpected null value" in e["message"]]


def test_incident_is_described_correctly() -> None:
    incident = build_incident("bad_deploy", START, MINUTES)

    assert incident is not None
    assert incident.root_cause_service == "orders-api"
    assert incident.root_cause_pattern == "Unexpected null value"
    assert "orders-api" in incident.affected_services


def test_deployment_and_rollback_lines_exist() -> None:
    incident = build_incident("bad_deploy", START, MINUTES)
    entries = make_logs()

    started = [e for e in entries if e["message"] == "Deployment of version 2.4.1 started"]
    rolled_back = [e for e in entries if e["message"] == "Rolled back to version 2.4.0"]

    assert len(started) == 1
    assert started[0]["timestamp"] == incident.start
    assert started[0]["trace_id"] is None
    assert len(rolled_back) == 1
    assert rolled_back[0]["timestamp"] == incident.end


def test_bug_errors_appear_only_during_the_incident() -> None:
    incident = build_incident("bad_deploy", START, MINUTES)

    for entry in bug_errors(make_logs()):
        assert incident.start <= entry["timestamp"] <= incident.end + timedelta(seconds=1)


def test_there_are_bug_errors() -> None:
    # About 25 are expected in this setup, so 10 is a safe minimum.
    assert len(bug_errors(make_logs())) > 10


def test_bug_errors_come_from_orders_api() -> None:
    for entry in bug_errors(make_logs()):
        assert entry["service"] == "orders-api"
        assert entry["level"] == "ERROR"


def test_database_stays_healthy() -> None:
    # In this incident the database is fine. No database timeouts must appear.
    timeouts = [e for e in make_logs() if "Connection timeout" in e["message"]]

    assert timeouts == []


def test_requests_hit_by_the_bug_return_status_500() -> None:
    lines_per_trace = defaultdict(list)
    for entry in make_logs():
        if entry["trace_id"] is not None:
            lines_per_trace[entry["trace_id"]].append(entry)

    bug_traces = [
        lines
        for lines in lines_per_trace.values()
        if any("Unexpected null value" in line["message"] for line in lines)
    ]

    assert len(bug_traces) > 10
    for lines in bug_traces:
        gateway_lines = [line for line in lines if line["service"] == "api-gateway"]
        assert any("status=500" in line["message"] for line in gateway_lines)
