"""Tests for the traffic generator (normal traffic, no incident)."""

import random
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from traffic import generate_logs

START = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
MINUTES = 5

SERVICES = {"api-gateway", "orders-api", "inventory", "postgres-proxy", "payments"}


def make_logs(seed: int = 1) -> list[dict]:
    """Helper: generate five minutes of normal logs with the given seed."""
    rng = random.Random(seed)
    return generate_logs(rng, START, MINUTES, requests_per_second=2.0)


def test_same_seed_gives_same_logs() -> None:
    assert make_logs(seed=1) == make_logs(seed=1)


def test_different_seed_gives_different_logs() -> None:
    assert make_logs(seed=1) != make_logs(seed=2)


def test_entries_are_sorted_by_time() -> None:
    timestamps = [entry["timestamp"] for entry in make_logs()]

    assert timestamps == sorted(timestamps)


def test_entries_have_expected_fields() -> None:
    for entry in make_logs():
        assert set(entry) == {"timestamp", "level", "service", "message", "trace_id"}
        assert entry["level"] in {"INFO", "WARN", "ERROR"}
        assert entry["service"] in SERVICES


def test_most_entries_are_info() -> None:
    entries = make_logs()
    info_count = sum(1 for entry in entries if entry["level"] == "INFO")

    # Healthy traffic: nearly everything is INFO, but not necessarily everything.
    assert info_count / len(entries) > 0.95


def test_every_request_touches_at_least_three_services() -> None:
    services_per_trace = defaultdict(set)
    for entry in make_logs():
        services_per_trace[entry["trace_id"]].add(entry["service"])

    for services in services_per_trace.values():
        assert len(services) >= 3


def test_entries_stay_inside_time_range() -> None:
    latest_allowed = START + timedelta(minutes=MINUTES, seconds=5)

    for entry in make_logs():
        assert START <= entry["timestamp"] <= latest_allowed
