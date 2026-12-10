"""Tests for the ingest service (reading a stored file into the database)."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

# Importing the models package makes sure every table is known to Base.
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models.log_entry import LogEntry
from app.db.models.parse_error import ParseError
from app.db.models.upload import Upload
from app.db.session import create_db_engine, create_session_factory
from app.services import ingest


@pytest.fixture
def session(tmp_path: Path) -> Iterator[Session]:
    """A session on a fresh SQLite file with all tables created."""
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'ingest.db').as_posix()}")
    Base.metadata.create_all(engine)
    with create_session_factory(engine)() as db_session:
        yield db_session
    engine.dispose()


def make_upload(session: Session, timezone: str = "UTC") -> Upload:
    """Add an upload row, like the upload endpoint does."""
    upload = Upload(
        filename="test.log",
        stored_path="test.log",
        size_bytes=1,
        sha256="0" * 64,
        source_timezone=timezone,
    )
    session.add(upload)
    session.commit()
    return upload


def good_lines(count: int) -> list[str]:
    """JSON lines that parse fine (count must be 60 or less: it is used as the seconds)."""
    return [
        json.dumps(
            {"timestamp": f"2026-01-01T12:00:{i:02d}Z", "service": "api", "message": f"event {i}"}
        )
        for i in range(count)
    ]


def ingest_lines(
    session: Session, tmp_path: Path, lines: list[str], timezone: str = "UTC"
) -> tuple[Upload, ingest.IngestResult]:
    """Write the lines to a file, create an upload and ingest it."""
    path = tmp_path / "data.log"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    upload = make_upload(session, timezone)
    return upload, ingest.ingest_upload(session, upload.id, path)


def log_rows(session: Session) -> list[LogEntry]:
    return list(session.scalars(select(LogEntry).order_by(LogEntry.line_number)))


def problem_rows(session: Session) -> list[ParseError]:
    return list(session.scalars(select(ParseError).order_by(ParseError.line_number)))


def test_jsonl_file_is_stored(session: Session, tmp_path: Path) -> None:
    lines = [
        json.dumps(
            {
                "timestamp": "2026-01-01T12:00:00Z",
                "level": "error",
                "service": "api",
                "message": "boom",
                "trace_id": "t1",
                "status": 500,
            }
        ),
        json.dumps({"timestamp": "2026-01-01T12:00:01Z", "level": "info", "service": "db"}),
        json.dumps({"timestamp": "2026-01-01T12:00:02Z", "message": "third"}),
    ]

    upload, result = ingest_lines(session, tmp_path, lines)

    assert (result.format, result.entries, result.problems) == ("jsonl", 3, 0)
    assert result.status == "ingested"
    assert (upload.status, upload.format) == ("ingested", "jsonl")

    rows = log_rows(session)
    assert [row.line_number for row in rows] == [1, 2, 3]
    assert rows[0].timestamp == datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    assert (rows[0].level, rows[0].service, rows[0].trace_id) == ("ERROR", "api", "t1")
    assert rows[0].extra == {"status": 500}
    assert (rows[2].level, rows[2].service) == ("UNKNOWN", "unknown")

    # The two entries without extra fields must hold a real NULL, not the JSON text "null".
    nulls = session.execute(text("SELECT COUNT(*) FROM log_entries WHERE extra IS NULL"))
    assert nulls.scalar_one() == 2


def test_bad_lines_become_parse_errors(session: Session, tmp_path: Path) -> None:
    lines = ['{"message": "no time"}', "not json at all", *good_lines(30)]

    upload, result = ingest_lines(session, tmp_path, lines)

    assert (result.entries, result.problems, result.problems_stored) == (30, 2, 2)
    assert upload.status == "ingested"

    problems = problem_rows(session)
    assert [problem.line_number for problem in problems] == [1, 2]
    assert problems[0].reason == "No timestamp field found."
    assert problems[1].raw_sample == "not json at all"


def test_stored_problems_are_capped(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest, "MAX_STORED_PROBLEMS", 3)
    lines = ['{"message": "no time"}'] * 10 + good_lines(40)

    _, result = ingest_lines(session, tmp_path, lines)

    assert (result.entries, result.problems, result.problems_stored) == (40, 10, 3)
    problems = problem_rows(session)
    assert [problem.line_number for problem in problems] == [0, 1, 2, 3]
    assert problems[0].reason == "7 more problems were not stored (only the first 3 are kept)."


def test_many_batches_are_all_saved(
    session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest, "BATCH_SIZE", 7)  # 30 rows means 5 batches, the last one short

    _, result = ingest_lines(session, tmp_path, good_lines(30))

    assert result.entries == 30
    assert [row.line_number for row in log_rows(session)] == list(range(1, 31))


def test_running_ingest_twice_does_not_duplicate_rows(session: Session, tmp_path: Path) -> None:
    upload, _ = ingest_lines(session, tmp_path, good_lines(5))

    ingest.ingest_upload(session, upload.id, tmp_path / "data.log")

    assert len(log_rows(session)) == 5


def test_missing_file_marks_the_upload_failed(session: Session, tmp_path: Path) -> None:
    upload = make_upload(session)

    with pytest.raises(OSError):
        ingest.ingest_upload(session, upload.id, tmp_path / "does_not_exist.log")

    assert upload.status == "failed"


def test_file_with_no_usable_entry_is_failed(session: Session, tmp_path: Path) -> None:
    lines = ['{"message": "no time"}'] * 10

    upload, result = ingest_lines(session, tmp_path, lines)

    assert (result.entries, result.problems, result.status) == (0, 10, "failed")
    assert upload.status == "failed"
    assert len(problem_rows(session)) == 10


def test_unknown_upload_id_is_an_error(session: Session, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        ingest.ingest_upload(session, 999, tmp_path / "data.log")


def test_secrets_do_not_reach_the_database(session: Session, tmp_path: Path) -> None:
    lines = [
        json.dumps(
            {
                "timestamp": f"2026-01-01T12:00:0{i}Z",
                "message": "login failed for bob@x.org",
                "password": "hunter2",
            }
        )
        for i in range(3)
    ]

    ingest_lines(session, tmp_path, lines)

    for row in log_rows(session):
        assert row.message == "login failed for [EMAIL]"
        assert row.extra == {"password": "[SECRET]"}


def test_source_timezone_is_used_for_text_logs(session: Session, tmp_path: Path) -> None:
    lines: list[Any] = [f"2026-01-01 17:30:0{i} INFO [api] request {i} done" for i in range(6)]

    upload, result = ingest_lines(session, tmp_path, lines, timezone="Asia/Kolkata")

    assert (result.format, result.entries) == ("text", 6)
    first = log_rows(session)[0]
    assert first.timestamp == datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)  # 17:30 in India
    assert (first.level, first.service) == ("INFO", "api")
    assert upload.status == "ingested"
