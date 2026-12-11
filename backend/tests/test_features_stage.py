"""Tests for the features stage, run through the worker."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.metric_window import MetricWindow
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.features import windows
from app.services import jobs, worker

# Three entries of one service: two in the first minute, one two minutes later.
LINES = [
    json.dumps({"timestamp": "2026-03-01T12:00:10Z", "service": "api", "message": "m"}),
    json.dumps({"timestamp": "2026-03-01T12:00:50Z", "service": "api", "message": "m"}),
    json.dumps({"timestamp": "2026-03-01T12:02:30Z", "service": "api", "message": "m"}),
]


def run_job(db_session: Session, tmp_path: Path, parameters: dict | None = None) -> AnalysisJob:
    """Store a file, queue a job for it, let the worker handle it, and return the job."""
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    (data_dir / "uploads" / "t.upload").write_text("\n".join(LINES) + "\n", encoding="utf-8")

    upload = Upload(filename="t.log", stored_path="uploads/t.upload", size_bytes=1, sha256="0" * 64)
    db_session.add(upload)
    db_session.commit()
    job = jobs.create_job(db_session, upload.id, parameters=parameters)

    worker.process_next_job(create_session_factory(db_session.get_bind()), data_dir)

    db_session.refresh(job)
    return job


def windows_of(db_session: Session, job: AnalysisJob) -> list[MetricWindow]:
    query = select(MetricWindow).where(MetricWindow.job_id == job.id)
    return list(db_session.scalars(query.order_by(MetricWindow.window_start)))


def test_the_default_window_is_one_minute(db_session: Session, tmp_path: Path) -> None:
    job = run_job(db_session, tmp_path)

    assert job.status == "completed"
    assert job.parameters == {"window_seconds": 60}  # the value used is written down
    rows = windows_of(db_session, job)
    assert [row.window_start.minute for row in rows] == [0, 1, 2]
    assert [row.entry_count for row in rows] == [2, 0, 1]


def test_the_window_size_comes_from_the_job_parameters(db_session: Session, tmp_path: Path) -> None:
    job = run_job(db_session, tmp_path, parameters={"window_seconds": 120})

    assert job.status == "completed"
    rows = windows_of(db_session, job)
    assert [row.window_start.minute for row in rows] == [0, 2]
    assert [row.entry_count for row in rows] == [2, 1]
    assert all(row.window_seconds == 120 for row in rows)


@pytest.mark.parametrize("bad_value", [0, "abc", 60.5])
def test_a_bad_window_size_fails_the_job_with_a_readable_message(
    db_session: Session, tmp_path: Path, bad_value: object
) -> None:
    job = run_job(db_session, tmp_path, parameters={"window_seconds": bad_value})

    assert job.status == "failed"
    assert job.error_message is not None
    assert "window_seconds" in job.error_message
    assert windows_of(db_session, job) == []


def test_too_many_windows_fail_the_job_with_a_readable_message(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(windows, "MAX_WINDOW_ROWS", 2)  # the file needs 3 windows

    job = run_job(db_session, tmp_path)

    assert job.status == "failed"
    assert job.error_message is not None
    assert "larger window" in job.error_message
    assert windows_of(db_session, job) == []
