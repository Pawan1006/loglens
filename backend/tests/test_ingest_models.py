"""Tests for the tables that hold parsed logs and analysis jobs."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AnalysisJob, LogEntry, LogTemplate, ParseError, Upload

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def make_upload(session: Session) -> Upload:
    """Save and return a minimal upload that other rows can point to."""
    upload = Upload(
        filename="app.log",
        stored_path="data/uploads/1.log",
        size_bytes=123,
        sha256="a" * 64,
    )
    session.add(upload)
    session.commit()
    return upload


def count_rows(session: Session, model: type) -> int:
    """How many rows the table of this model has."""
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_job_defaults(db_session: Session) -> None:
    upload = make_upload(db_session)
    job = AnalysisJob(upload_id=upload.id)
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    assert job.status == "queued"
    assert job.progress == 0
    assert job.started_at is None
    assert job.finished_at is None
    assert job.created_at.tzinfo is not None  # comes back as UTC


def test_log_entry_defaults(db_session: Session) -> None:
    upload = make_upload(db_session)
    entry = LogEntry(upload_id=upload.id, line_number=1, timestamp=NOW, message="hello")
    db_session.add(entry)
    db_session.commit()
    db_session.refresh(entry)

    assert entry.level == "UNKNOWN"
    assert entry.service == "unknown"
    assert entry.template_id is None
    assert entry.trace_id is None
    assert entry.extra is None


def test_log_entry_keeps_template_and_extra_fields(db_session: Session) -> None:
    upload = make_upload(db_session)
    template = LogTemplate(
        upload_id=upload.id, template_hash="h1", template_text="Timeout after <NUM> ms"
    )
    db_session.add(template)
    db_session.commit()

    entry = LogEntry(
        upload_id=upload.id,
        line_number=1,
        timestamp=NOW,
        level="ERROR",
        service="db",
        message="Timeout after 5000 ms",
        template_id=template.id,
        trace_id="abc123",
        extra={"status": 500, "latency_ms": 5000},
    )
    db_session.add(entry)
    db_session.commit()
    db_session.refresh(entry)

    assert entry.template_id == template.id
    assert entry.extra == {"status": 500, "latency_ms": 5000}
    assert entry.timestamp == NOW


def test_deleting_an_upload_deletes_its_rows(db_session: Session) -> None:
    upload = make_upload(db_session)
    template = LogTemplate(upload_id=upload.id, template_hash="h1", template_text="t")
    db_session.add(template)
    db_session.commit()
    db_session.add_all(
        [
            LogEntry(
                upload_id=upload.id,
                line_number=1,
                timestamp=NOW,
                message="m",
                template_id=template.id,
            ),
            ParseError(upload_id=upload.id, line_number=2, reason="no timestamp", raw_sample="x"),
            AnalysisJob(upload_id=upload.id),
        ]
    )
    db_session.commit()

    db_session.delete(upload)
    db_session.commit()

    # The database removed the child rows by itself (ON DELETE CASCADE).
    assert count_rows(db_session, LogEntry) == 0
    assert count_rows(db_session, LogTemplate) == 0
    assert count_rows(db_session, ParseError) == 0
    assert count_rows(db_session, AnalysisJob) == 0


def test_same_template_cannot_be_stored_twice_for_one_upload(db_session: Session) -> None:
    upload = make_upload(db_session)
    db_session.add(LogTemplate(upload_id=upload.id, template_hash="h1", template_text="t"))
    db_session.commit()

    db_session.add(LogTemplate(upload_id=upload.id, template_hash="h1", template_text="t"))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_entry_must_point_to_an_existing_upload(db_session: Session) -> None:
    db_session.add(LogEntry(upload_id=999, line_number=1, timestamp=NOW, message="m"))

    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()
