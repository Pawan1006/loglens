"""Tests for the db_timeout incident."""

import random
from collections import defaultdict
from datetime import UTC, datetime, timedelta

import pytest

from incidents import build_incident
from traffic import generate_logs

START = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
MINUTES = 10


def make_incident_logs(seed: int = 1) -> list[dict]:
    """Helper: generate ten minutes of logs that contain the db_timeout incident."""
    incident = build_incident("db_timeout", START, MINUTES)
    rng = random.Random(seed)
    return generate_logs(rng, START, MINUTES, requests_per_second=2.0, incident=incident)


def test_normal_baseline_has_no_incident() -> None:
    assert build_incident("normal_baseline", START, MINUTES) is None


def test_unknown_scenario_is_rejected() -> None:
    with pytest.raises(ValueError):
        build_incident("does_not_exist", START, MINUTES)


def test_incident_window_is_inside_the_dataset() -> None:
    incident = build_incident("db_timeout", START, MINUTES)

    assert incident is not None
    assert incident.start > START
    assert incident.end < START + timedelta(minutes=MINUTES)


def test_incident_logs_are_repeatable() -> None:
    assert make_incident_logs(seed=1) == make_incident_logs(seed=1)


def test_timeout_errors_appear_only_during_the_incident() -> None:
    incident = build_incident("db_timeout", START, MINUTES)
    timeouts = [e for e in make_incident_logs() if "Connection timeout" in e["message"]]

    # The error is written 5 seconds after the query started, so allow a little extra time.
    latest_allowed = incident.end + timedelta(seconds=6)
    for entry in timeouts:
        assert incident.start <= entry["timestamp"] <= latest_allowed


def test_there_are_many_timeout_errors() -> None:
    timeouts = [e for e in make_incident_logs() if "Connection timeout" in e["message"]]

    assert len(timeouts) > 50


def test_payment_traffic_drops_during_the_incident() -> None:
    incident = build_incident("db_timeout", START, MINUTES)
    entries = make_incident_logs()

    payments = [e for e in entries if e["service"] == "payments"]
    before = [e for e in payments if e["timestamp"] < incident.start]
    during = [e for e in payments if incident.start <= e["timestamp"] < incident.end]

    seconds_before = (incident.start - START).total_seconds()
    seconds_during = (incident.end - incident.start).total_seconds()

    rate_before = len(before) / seconds_before
    rate_during = len(during) / seconds_during
    assert rate_during < 0.6 * rate_before


def test_a_failed_request_shows_errors_in_several_services() -> None:
    services_per_trace = defaultdict(set)
    for entry in make_incident_logs():
        if entry["level"] == "ERROR":
            services_per_trace[entry["trace_id"]].add(entry["service"])

    # At least one request failed with errors in the database, the caller and the gateway.
    failed_requests = [s for s in services_per_trace.values() if "postgres-proxy" in s]
    assert any("api-gateway" in s and len(s) >= 3 for s in failed_requests)
