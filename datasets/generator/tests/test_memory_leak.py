"""Tests for the memory_leak incident."""

import random
from datetime import UTC, datetime, timedelta

from incidents import build_incident
from traffic import generate_logs

START = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
MINUTES = 10


def make_leak_logs(seed: int = 1) -> list[dict]:
    """Helper: generate ten minutes of logs that contain the memory_leak incident."""
    incident = build_incident("memory_leak", START, MINUTES)
    rng = random.Random(seed)
    return generate_logs(rng, START, MINUTES, requests_per_second=2.0, incident=incident)


def pauses(entries: list[dict]) -> list[dict]:
    return [e for e in entries if "Garbage collection pause" in e["message"]]


def test_the_leak_starts_at_30_percent_and_lasts_half_of_the_dataset() -> None:
    incident = build_incident("memory_leak", START, MINUTES)

    assert incident is not None
    assert incident.start == START + timedelta(minutes=3)
    assert incident.end == START + timedelta(minutes=8)
    assert incident.root_cause_service == "orders-api"


def test_progress_goes_from_zero_to_one() -> None:
    incident = build_incident("memory_leak", START, MINUTES)

    assert incident.progress(incident.start) == 0.0
    assert incident.progress(incident.start + (incident.end - incident.start) / 2) == 0.5
    assert incident.progress(START) == 0.0  # before the incident
    assert incident.progress(incident.end + timedelta(minutes=1)) == 1.0  # after it


def test_pause_warnings_appear_only_during_the_leak() -> None:
    incident = build_incident("memory_leak", START, MINUTES)
    warnings = pauses(make_leak_logs())

    assert len(warnings) > 20
    for entry in warnings:
        assert entry["service"] == "orders-api"
        assert entry["level"] == "WARN"
        assert incident.start <= entry["timestamp"] < incident.end


def test_pause_warnings_get_more_frequent_as_the_leak_grows() -> None:
    incident = build_incident("memory_leak", START, MINUTES)
    middle = incident.start + (incident.end - incident.start) / 2
    warnings = pauses(make_leak_logs())

    first_half = [e for e in warnings if e["timestamp"] < middle]
    second_half = [e for e in warnings if e["timestamp"] >= middle]
    assert len(second_half) > 2 * len(first_half)


def test_orders_crash_only_near_the_end_of_the_leak() -> None:
    incident = build_incident("memory_leak", START, MINUTES)
    crashes = [e for e in make_leak_logs() if "OutOfMemoryError" in e["message"]]

    crash_zone_start = incident.start + 0.85 * (incident.end - incident.start)
    assert crashes
    for entry in crashes:
        assert crash_zone_start <= entry["timestamp"] < incident.end


def test_the_service_restarts_when_the_leak_ends() -> None:
    incident = build_incident("memory_leak", START, MINUTES)
    restarts = [e for e in make_leak_logs() if "restarted" in e["message"]]

    assert len(restarts) == 1
    assert restarts[0]["timestamp"] == incident.end
    assert restarts[0]["service"] == "orders-api"
    assert restarts[0]["trace_id"] is None


def test_leak_logs_are_repeatable() -> None:
    assert make_leak_logs(seed=1) == make_leak_logs(seed=1)