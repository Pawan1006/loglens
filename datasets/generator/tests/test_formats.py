"""Tests for how log entries are written to files."""

import csv
import json
from datetime import UTC, datetime
from pathlib import Path

from generate import (
    default_format,
    format_plain_line,
    format_timestamp,
    write_csv,
    write_json_array,
    write_jsonl,
)


def make_entry(level: str) -> dict:
    """Helper: one pipeline log entry with the given level."""
    return {
        "timestamp": datetime(2026, 3, 1, 10, 0, 3, 482000, tzinfo=UTC),
        "level": level,
        "service": "ingest.Parser",
        "thread": "worker-2",
        "message": "Parsed 10 records, 2 rejected (job=1000)",
    }


def test_plain_text_line_layout() -> None:
    line = format_plain_line(make_entry("INFO"))

    expected = (
        "2026-03-01 10:00:03,482 INFO    [worker-2] ingest.Parser - "
        "Parsed 10 records, 2 rejected (job=1000)"
    )
    assert line == expected


def test_plain_text_calls_warnings_warning() -> None:
    line = format_plain_line(make_entry("WARN"))

    assert " WARNING [worker-2] " in line


def test_json_timestamps_end_with_z() -> None:
    moment = datetime(2026, 3, 1, 10, 0, 3, 482000, tzinfo=UTC)

    assert format_timestamp(moment) == "2026-03-01T10:00:03.482Z"


def test_plain_text_line_without_thread_omits_the_brackets() -> None:
    entry = {
        "timestamp": datetime(2026, 3, 1, 10, 0, 3, 482000, tzinfo=UTC),
        "level": "INFO",
        "service": "api-gateway",
        "message": "GET /api/products received",
        "trace_id": "9f3a1c2e",
    }

    expected = "2026-03-01 10:00:03,482 INFO    api-gateway - GET /api/products received"
    assert format_plain_line(entry) == expected


def test_csv_keeps_commas_and_quotes_inside_messages(tmp_path: Path) -> None:
    entry = make_entry("INFO")
    entry["message"] = 'Parsed 10 records, 2 rejected ("job" 1000)'
    path = tmp_path / "logs.csv"

    write_csv([entry], path)

    with open(path, encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 1
    assert list(rows[0]) == ["timestamp", "level", "service", "message", "thread"]
    assert rows[0]["message"] == entry["message"]
    assert rows[0]["timestamp"] == "2026-03-01T10:00:03.482Z"


def test_csv_writes_a_missing_trace_id_as_empty_text(tmp_path: Path) -> None:
    entry = {
        "timestamp": datetime(2026, 3, 1, 10, 5, 0, tzinfo=UTC),
        "level": "INFO",
        "service": "orders-api",
        "message": "Deployment of version 2.4.1 started",
        "trace_id": None,
    }
    path = tmp_path / "logs.csv"

    write_csv([entry], path)

    with open(path, encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert rows[0]["trace_id"] == ""


def test_json_array_is_valid_json(tmp_path: Path) -> None:
    path = tmp_path / "logs.json"

    write_json_array([make_entry("INFO"), make_entry("WARN")], path)

    with open(path, encoding="utf-8") as file:
        loaded = json.load(file)
    assert len(loaded) == 2
    assert loaded[0]["timestamp"] == "2026-03-01T10:00:03.482Z"


def test_jsonl_has_one_object_per_line(tmp_path: Path) -> None:
    path = tmp_path / "logs.jsonl"

    write_jsonl([make_entry("INFO"), make_entry("WARN"), make_entry("ERROR")], path)

    with open(path, encoding="utf-8") as file:
        lines = file.read().splitlines()
    assert len(lines) == 3
    assert json.loads(lines[2])["level"] == "ERROR"


def test_default_format_depends_on_the_system() -> None:
    assert default_format("shop") == "jsonl"
    assert default_format("pipeline") == "plain_text"
