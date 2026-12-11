"""Tests for saving time windows in the database."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.log_entry import LogEntry
from app.db.models.metric_window import MetricWindow
from app.db.models.upload import Upload
from app.features import windows
from app.features.windows import TooManyWindowsError
from app.services import features, jobs


def make_upload(session: Session) -> Upload:
    upload = Upload(
        filename="test.log",
        stored_path="uploads/test.upload",
        size_bytes=1,
        sha256="0" * 64,
    )
    session.add(upload)
    session.commit()
    return upload


def add_entry(
    session: Session,
    upload: Upload,
    minute: int,
    second: int,
    service: str = "api",
    level: str = "INFO",
    trace_id: str | None = None,
) -> None:
    session.add(
        LogEntry(
            upload_id=upload.id,
            line_number=1,
            timestamp=datetime(2026, 3, 1, 10, minute, second, tzinfo=UTC),
            level=level,
            service=service,
            message="m",
            trace_id=trace_id,
        )
    )
    session.commit()


def make_job_with_entries(session: Session) -> AnalysisJob:
    """A job whose upload has: api 10:00 (2 entries, 1 error), api 10:02 (1 entry), db 10:00."""
    upload = make_upload(session)
    add_entry(session, upload, 0, 10)
    add_entry(session, upload, 0, 50, level="ERROR")
    add_entry(session, upload, 2, 10, trace_id="t1")
    add_entry(session, upload, 0, 20, service="db")
    return jobs.create_job(session, upload.id)


def saved_windows(session: Session, job: AnalysisJob) -> list[MetricWindow]:
    query = select(MetricWindow).where(MetricWindow.job_id == job.id)
    return list(session.scalars(query.order_by(MetricWindow.service, MetricWindow.window_start)))


def test_windows_are_saved_with_zero_rows_for_silent_windows(db_session: Session) -> None:
    job = make_job_with_entries(db_session)

    count = features.save_windows(db_session, job, 60)

    rows = saved_windows(db_session, job)
    assert count == len(rows) == 6  # 2 services x 3 minutes
    summary = {
        (row.service, row.window_start.minute): (
            row.entry_count,
            row.error_count,
            row.features["trace_count"],
        )
        for row in rows
    }
    assert summary == {
        ("api", 0): (2, 1, 0),
        ("api", 1): (0, 0, 0),  # silent minute: a row with zeros
        ("api", 2): (1, 0, 1),
        ("db", 0): (1, 0, 0),
        ("db", 1): (0, 0, 0),
        ("db", 2): (0, 0, 0),
    }
    assert all(row.window_seconds == 60 for row in rows)
    assert all(row.new_template_count == 0 for row in rows)


def test_only_the_entries_of_the_jobs_upload_are_used(db_session: Session) -> None:
    job = make_job_with_entries(db_session)
    other = make_upload(db_session)
    add_entry(db_session, other, 1, 0, service="other-service")

    features.save_windows(db_session, job, 60)

    assert {row.service for row in saved_windows(db_session, job)} == {"api", "db"}


def test_saving_twice_replaces_the_windows(db_session: Session) -> None:
    job = make_job_with_entries(db_session)
    features.save_windows(db_session, job, 60)

    count = features.save_windows(db_session, job, 60)

    assert count == 6
    assert len(saved_windows(db_session, job)) == 6


def test_too_many_windows_save_nothing(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = make_job_with_entries(db_session)
    monkeypatch.setattr(windows, "MAX_WINDOW_ROWS", 2)

    with pytest.raises(TooManyWindowsError):
        features.save_windows(db_session, job, 60)

    assert saved_windows(db_session, job) == []


def test_many_batches_are_all_saved(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    job = make_job_with_entries(db_session)
    monkeypatch.setattr(features, "BATCH_SIZE", 2)  # 6 rows means 3 insert statements

    features.save_windows(db_session, job, 60)

    assert len(saved_windows(db_session, job)) == 6
