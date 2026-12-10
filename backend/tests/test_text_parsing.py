"""Tests for reading plain-text logs."""

import io
from pathlib import Path

import pytest

from app.parsing.format_detection import detect_file_format
from app.parsing.reader import read_records
from app.parsing.records import ParseProblem, RawRecord
from app.parsing.text_logs import MAX_MESSAGE_CHARS, read_text


def parse(text: str) -> list[RawRecord | ParseProblem]:
    """Read a text log held in a string."""
    return list(read_text(io.StringIO(text)))


def only_records(items: list[RawRecord | ParseProblem]) -> list[RawRecord]:
    return [item for item in items if isinstance(item, RawRecord)]


def only_problems(items: list[RawRecord | ParseProblem]) -> list[ParseProblem]:
    return [item for item in items if isinstance(item, ParseProblem)]


def test_python_logging_style() -> None:
    text = (
        "2026-01-01 12:00:00,123 INFO app started\n"
        "2026-01-01 12:00:01,456 ERROR db timeout, retrying\n"
    )

    records = only_records(parse(text))

    assert [r.line_number for r in records] == [1, 2]
    assert records[0].fields == {
        "timestamp": "2026-01-01 12:00:00,123",
        "level": "INFO",
        "message": "app started",
    }
    assert records[1].fields["level"] == "ERROR"
    assert records[1].fields["message"] == "db timeout, retrying"


def test_iso_timestamp_with_t_and_zone() -> None:
    records = only_records(parse("2026-01-01T12:00:00.250Z WARNING disk almost full\n"))

    assert records[0].fields == {
        "timestamp": "2026-01-01T12:00:00.250Z",
        "level": "WARNING",
        "message": "disk almost full",
    }


def test_bracketed_timestamp_level_and_service() -> None:
    records = only_records(parse("[2026-01-01 12:00:00] [ERROR] [db] connection lost\n"))

    assert records[0].fields == {
        "timestamp": "2026-01-01 12:00:00",
        "level": "ERROR",
        "service": "db",
        "message": "connection lost",
    }


def test_pipe_separated_columns() -> None:
    records = only_records(parse("2026-01-01 12:00:00.123 | ERROR | db | connection lost\n"))

    assert records[0].fields == {
        "timestamp": "2026-01-01 12:00:00.123",
        "level": "ERROR",
        "service": "db",
        "message": "connection lost",
    }


def test_logger_name_before_a_colon() -> None:
    records = only_records(
        parse("2026-01-01 12:00:00,123 WARNING pipeline.uploader: retry 1 of 3\n")
    )

    assert records[0].fields["service"] == "pipeline.uploader"
    assert records[0].fields["message"] == "retry 1 of 3"


@pytest.mark.parametrize("message", ["Timeout: no answer", "failed: no route"])
def test_ordinary_word_before_a_colon_is_not_a_service(message: str) -> None:
    records = only_records(parse(f"2026-01-01 12:00:00 ERROR {message}\n"))

    assert "service" not in records[0].fields
    assert records[0].fields["message"] == message


def test_key_value_pairs_become_fields() -> None:
    text = '2026-01-01 12:00:00 INFO [api] trace_id=abc123 user="jane doe" order placed\n'

    records = only_records(parse(text))

    assert records[0].fields == {
        "timestamp": "2026-01-01 12:00:00",
        "level": "INFO",
        "service": "api",
        "trace_id": "abc123",
        "user": "jane doe",
        "message": "order placed",
    }


@pytest.mark.parametrize("message", ["server started", "Error connecting to db"])
def test_line_without_a_level(message: str) -> None:
    records = only_records(parse(f"2026-01-01 12:00:00 {message}\n"))

    assert "level" not in records[0].fields
    assert records[0].fields["message"] == message


def test_lowercase_bracketed_level() -> None:
    records = only_records(parse("2026-01-01 12:00:00 [info] started\n"))

    assert records[0].fields["level"] == "info"  # kept as written; normalized in a later step


def test_stack_trace_lines_are_joined() -> None:
    text = (
        "2026-01-01 12:00:00 ERROR [api] Unhandled exception\n"
        "Traceback (most recent call last):\n"
        '  File "app.py", line 3, in handler\n'
        "ValueError: bad value\n"
        "2026-01-01 12:00:01 INFO [api] recovered\n"
    )

    records = only_records(parse(text))

    assert [r.line_number for r in records] == [1, 5]
    assert records[0].fields["message"] == (
        "Unhandled exception\n"
        "Traceback (most recent call last):\n"
        '  File "app.py", line 3, in handler\n'
        "ValueError: bad value"
    )
    assert records[1].fields["message"] == "recovered"


def test_very_long_continuation_is_cut() -> None:
    # Five normal records, then one with a huge stack trace. The records are only a small
    # share of the lines, but the style is still recognised (there are at least 5 of them).
    text = "2026-01-01 12:00:00 INFO ok\n" * 5
    text += "2026-01-01 12:00:05 ERROR boom\n" + "0123456789\n" * 5000

    records = only_records(parse(text))

    assert len(records) == 6
    assert len(records[-1].fields["message"]) <= MAX_MESSAGE_CHARS
    assert records[-1].fields["message_truncated"] is True
    assert "message_truncated" not in records[0].fields


def test_lines_before_the_first_record_are_problems() -> None:
    items = parse("garbage line\n2026-01-01 12:00:00 INFO ok\n")

    assert len(items) == 2
    assert isinstance(items[0], ParseProblem)
    assert items[0].line_number == 1
    assert items[0].raw_sample == "garbage line"
    assert isinstance(items[1], RawRecord)
    assert items[1].line_number == 2


def test_unrecognized_file_gives_only_problems() -> None:
    items = parse("hello\nworld\n")

    assert only_records(items) == []
    assert len(only_problems(items)) == 2


def test_blank_lines_are_ignored_but_counted() -> None:
    records = only_records(parse("2026-01-01 12:00:00 INFO a\n\n2026-01-01 12:00:02 INFO b\n"))

    assert [r.line_number for r in records] == [1, 3]
    assert records[0].fields["message"] == "a"


def test_syslog_style() -> None:
    text = "Jan  1 12:00:00 host1 app[123]: started\nJan  1 12:00:01 host1 kernel: oops\n"

    records = only_records(parse(text))

    assert records[0].fields == {
        "timestamp": "Jan  1 12:00:00",
        "host": "host1",
        "service": "app",
        "pid": "123",
        "message": "started",
    }
    assert records[1].fields["service"] == "kernel"
    assert "pid" not in records[1].fields


def test_syslog_line_without_a_program() -> None:
    records = only_records(parse("Jan  1 12:00:00 host1 just some text\n"))

    assert "service" not in records[0].fields
    assert records[0].fields["message"] == "just some text"


def test_read_records_handles_a_text_file(tmp_path: Path) -> None:
    path = tmp_path / "app.log"
    text = "2026-01-01 12:00:00 INFO a\n2026-01-01 12:00:01 ERROR b\n"
    path.write_bytes(text.encode("utf-16"))  # like PowerShell writes it

    detection = detect_file_format(path)
    records = only_records(list(read_records(path, detection)))

    assert detection.format == "text"
    assert [r.fields["message"] for r in records] == ["a", "b"]


def test_read_records_still_handles_structured_files(tmp_path: Path) -> None:
    path = tmp_path / "app.log"
    path.write_text('{"a": 1}\n{"a": 2}\n', encoding="utf-8")

    records = only_records(list(read_records(path, detect_file_format(path))))

    assert [r.fields for r in records] == [{"a": 1}, {"a": 2}]


def test_thread_in_brackets_and_logger_before_a_dash() -> None:
    text = "2026-01-01 12:00:00,123 INFO    [worker-1] ingest.Reader - Read 25 records (job=1000)\n"

    records = only_records(parse(text))

    assert records[0].fields == {
        "timestamp": "2026-01-01 12:00:00,123",
        "level": "INFO",
        "service": "ingest.Reader",  # the logger is the service...
        "thread": "worker-1",  # ...and the bracketed name is kept as the thread
        "message": "Read 25 records (job=1000)",
    }


def test_logger_before_a_dash_without_a_thread() -> None:
    records = only_records(parse("2026-01-01 12:00:00 WARNING storage.Client - Upload failed\n"))

    assert records[0].fields["service"] == "storage.Client"
    assert "thread" not in records[0].fields
    assert records[0].fields["message"] == "Upload failed"


@pytest.mark.parametrize("message", ["Retry - giving up", "disk full - cannot write"])
def test_a_dash_after_ordinary_words_is_not_a_logger(message: str) -> None:
    records = only_records(parse(f"2026-01-01 12:00:00 ERROR {message}\n"))

    assert "service" not in records[0].fields
    assert records[0].fields["message"] == message


def test_bracketed_service_stays_a_service_when_no_logger_follows() -> None:
    records = only_records(parse("2026-01-01 12:00:00 INFO [api] see docs.example.com for help\n"))

    assert records[0].fields["service"] == "api"
    assert "thread" not in records[0].fields
    assert records[0].fields["message"] == "see docs.example.com for help"
