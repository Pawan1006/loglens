"""Checks on the generated sample datasets, against their answer keys (*.labels.json).

The expected numbers below were taken from a real run of scripts.ingest_report. If a later
change to the parser alters them, these tests tell us.
"""

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from app.parsing.format_detection import FormatDetection, detect_file_format
from app.parsing.normalize import make_context, normalize_records
from app.parsing.reader import read_records
from app.parsing.records import NormalizedEntry, ParseProblem

# tests -> backend -> repository root -> datasets/samples
SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"
CONTEXT = make_context("UTC", datetime(2026, 6, 15, tzinfo=UTC))

# (file, format, number of entries, entries per level)
EXPECTED = [
    ("bad_deploy.jsonl", "jsonl", 2655, {"ERROR": 41, "INFO": 2605, "WARNING": 9}),
    ("db_timeout.jsonl", "jsonl", 2806, {"ERROR": 250, "INFO": 2399, "WARNING": 157}),
    ("normal_baseline.jsonl", "jsonl", 2676, {"ERROR": 4, "INFO": 2664, "WARNING": 8}),
    ("storage_outage.log", "text", 2084, {"ERROR": 113, "INFO": 1825, "WARNING": 146}),
]
ALL_FILES = [row[0] for row in EXPECTED]
FILES_WITH_AN_INCIDENT = ["bad_deploy.jsonl", "db_timeout.jsonl", "storage_outage.log"]


def load(name: str) -> tuple[FormatDetection, list[NormalizedEntry], list[ParseProblem]]:
    """Detect, read and normalize one sample file."""
    path = SAMPLES / name
    detection = detect_file_format(path)
    entries: list[NormalizedEntry] = []
    problems: list[ParseProblem] = []
    for item in normalize_records(read_records(path, detection), CONTEXT):
        if isinstance(item, NormalizedEntry):
            entries.append(item)
        else:
            problems.append(item)
    return detection, entries, problems


def labels(name: str) -> dict[str, Any]:
    """The answer key of a sample file (bad_deploy.jsonl -> bad_deploy.labels.json)."""
    path = SAMPLES / f"{Path(name).stem}.labels.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(("name", "file_format", "entry_count", "levels"), EXPECTED)
def test_every_line_is_read(
    name: str, file_format: str, entry_count: int, levels: dict[str, int]
) -> None:
    detection, entries, problems = load(name)

    assert detection.format == file_format
    assert problems == []
    assert len(entries) == entry_count
    assert dict(Counter(entry.level for entry in entries)) == levels


@pytest.mark.parametrize("name", ALL_FILES)
def test_all_timestamps_are_inside_the_labelled_window(name: str) -> None:
    key = labels(name)
    start = datetime.fromisoformat(key["start"])
    end = start + timedelta(minutes=key["duration_minutes"])

    _, entries, _ = load(name)

    assert all(start <= entry.timestamp < end for entry in entries)


@pytest.mark.parametrize("name", FILES_WITH_AN_INCIDENT)
def test_the_incident_can_be_found_in_the_entries(name: str) -> None:
    incident = labels(name)["incidents"][0]

    _, entries, _ = load(name)

    services = {entry.service for entry in entries}
    assert incident["root_cause_service"] in services
    for service in incident["affected_services"]:
        assert service in services
    assert any(incident["root_cause_pattern"] in entry.message for entry in entries)


def test_pipeline_log_uses_the_logger_as_the_service_and_keeps_the_thread() -> None:
    _, entries, _ = load("storage_outage.log")

    first, second = entries[0], entries[1]
    assert (first.service, first.message) == (
        "scheduler.Scheduler",
        "Job 1000 started (partition=18)",
    )
    assert first.extra == {"thread": "scheduler-1"}
    assert (second.service, second.extra) == ("ingest.Reader", {"thread": "worker-1"})
    assert second.message == "Read 2506 records from partition 18 (job=1000)"
    assert not any(entry.service.startswith(("worker-", "scheduler-")) for entry in entries)
