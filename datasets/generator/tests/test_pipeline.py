"""Tests for the data pipeline system (normal traffic and the storage outage)."""

import random
from datetime import UTC, datetime, timedelta

from incidents import build_incident
from pipeline_traffic import generate_pipeline_logs

START = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
MINUTES = 10

LOGGERS = {
    "scheduler.Scheduler",
    "ingest.Reader",
    "ingest.Parser",
    "ingest.Writer",
    "storage.Client",
}


def make_logs(with_incident: bool = False, seed: int = 1) -> list[dict]:
    """Helper: generate ten minutes of pipeline logs, with or without the incident."""
    incident = build_incident("storage_outage", START, MINUTES) if with_incident else None
    rng = random.Random(seed)
    return generate_pipeline_logs(rng, START, MINUTES, jobs_per_second=1.0, incident=incident)


def test_same_seed_gives_same_logs() -> None:
    assert make_logs(seed=1) == make_logs(seed=1)


def test_entries_have_expected_fields() -> None:
    for entry in make_logs():
        assert set(entry) == {"timestamp", "level", "service", "message", "thread"}
        assert entry["level"] in {"INFO", "WARN", "ERROR"}
        assert entry["service"] in LOGGERS


def test_entries_are_sorted_by_time() -> None:
    timestamps = [entry["timestamp"] for entry in make_logs()]

    assert timestamps == sorted(timestamps)


def test_normal_pipeline_is_mostly_info() -> None:
    entries = make_logs()
    info_count = sum(1 for entry in entries if entry["level"] == "INFO")

    assert info_count / len(entries) > 0.95


def test_upload_failures_appear_only_during_the_incident() -> None:
    incident = build_incident("storage_outage", START, MINUTES)
    failures = [e for e in make_logs(with_incident=True) if "Upload failed after" in e["message"]]

    # The error is written 4.5 seconds after the upload started, so allow a little extra time.
    latest_allowed = incident.end + timedelta(seconds=6)
    for entry in failures:
        assert incident.start <= entry["timestamp"] <= latest_allowed


def test_there_are_many_upload_failures() -> None:
    failures = [e for e in make_logs(with_incident=True) if "Upload failed after" in e["message"]]

    assert len(failures) > 30


def test_successful_writes_drop_during_the_incident() -> None:
    incident = build_incident("storage_outage", START, MINUTES)
    entries = make_logs(with_incident=True)

    writes = [
        e for e in entries if e["service"] == "ingest.Writer" and e["message"].startswith("Wrote ")
    ]
    before = [e for e in writes if e["timestamp"] < incident.start]
    during = [e for e in writes if incident.start <= e["timestamp"] < incident.end]

    rate_before = len(before) / (incident.start - START).total_seconds()
    rate_during = len(during) / (incident.end - incident.start).total_seconds()
    assert rate_during < 0.6 * rate_before


def test_scheduler_reports_failed_jobs() -> None:
    failed_jobs = [
        e
        for e in make_logs(with_incident=True)
        if e["service"] == "scheduler.Scheduler" and "failed after" in e["message"]
    ]

    assert len(failed_jobs) > 30
