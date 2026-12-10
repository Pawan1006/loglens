"""Tests for the worker: running jobs, failing them politely, and the thread."""

import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

# Importing the models package makes sure every table is known to Base.
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models.analysis_job import AnalysisJob
from app.db.models.log_entry import LogEntry
from app.db.models.upload import Upload
from app.db.session import create_db_engine, create_session_factory
from app.services import jobs, storage, worker


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    """A session factory for a fresh SQLite file with all tables created."""
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'worker.db').as_posix()}")
    Base.metadata.create_all(engine)
    yield create_session_factory(engine)
    engine.dispose()


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    path = tmp_path / "data"
    path.mkdir()
    return path


def good_text(count: int) -> str:
    """A JSON-lines log that parses fine (count must be 60 or less)."""
    lines = [
        json.dumps({"timestamp": f"2026-01-01T12:00:{i:02d}Z", "service": "api", "message": "m"})
        for i in range(count)
    ]
    return "\n".join(lines) + "\n"


def queue_upload(
    session_factory: sessionmaker[Session], data_dir: Path, text: str | None
) -> tuple[int, int]:
    """Create an upload (with its file, unless text is None) and queue a job for it.

    Returns (upload_id, job_id).
    """
    relative_path = "uploads/test.upload"
    if text is not None:
        (data_dir / "uploads").mkdir(exist_ok=True)
        (data_dir / relative_path).write_text(text, encoding="utf-8")

    with session_factory() as session:
        upload = Upload(
            filename="test.log",
            stored_path=relative_path,
            size_bytes=1,
            sha256="0" * 64,
        )
        session.add(upload)
        session.commit()
        job = jobs.create_job(session, upload.id)
        return upload.id, job.id


def read_job(session_factory: sessionmaker[Session], job_id: int) -> AnalysisJob:
    with session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job is not None
        return job


def read_upload(session_factory: sessionmaker[Session], upload_id: int) -> Upload:
    with session_factory() as session:
        upload = session.get(Upload, upload_id)
        assert upload is not None
        return upload


def count_entries(session_factory: sessionmaker[Session], upload_id: int) -> int:
    with session_factory() as session:
        query = select(func.count()).select_from(LogEntry).where(LogEntry.upload_id == upload_id)
        return session.scalar(query) or 0


def wait_for(condition: Callable[[], bool], timeout: float = 10.0) -> bool:
    """Check the condition until it is true or the time is up."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


# --- Turning a stored path into a real path ---


def test_resolve_stored_path_gives_the_real_file_path(tmp_path: Path) -> None:
    result = storage.resolve_stored_path(tmp_path, "uploads/a.upload")

    assert result == (tmp_path / "uploads" / "a.upload").resolve()


@pytest.mark.parametrize("relative", ["../outside.txt", "uploads/../../outside.txt"])
def test_resolve_refuses_paths_that_leave_the_data_folder(tmp_path: Path, relative: str) -> None:
    with pytest.raises(storage.StorageError):
        storage.resolve_stored_path(tmp_path, relative)


def test_resolve_refuses_an_absolute_path(tmp_path: Path) -> None:
    with pytest.raises(storage.StorageError):
        storage.resolve_stored_path(tmp_path, str(tmp_path.parent / "outside.txt"))


# --- Running jobs (no thread needed) ---


def test_a_queued_job_is_run_to_completion(
    session_factory: sessionmaker[Session], data_dir: Path
) -> None:
    upload_id, job_id = queue_upload(session_factory, data_dir, good_text(10))

    handled = worker.process_next_job(session_factory, data_dir)

    assert handled is True
    job = read_job(session_factory, job_id)
    assert (job.status, job.progress, job.error_message) == ("completed", 100, None)
    assert read_upload(session_factory, upload_id).status == "ingested"
    assert count_entries(session_factory, upload_id) == 10


def test_an_empty_queue_means_nothing_to_do(
    session_factory: sessionmaker[Session], data_dir: Path
) -> None:
    assert worker.process_next_job(session_factory, data_dir) is False


def test_a_missing_file_fails_the_job_with_a_readable_message(
    session_factory: sessionmaker[Session], data_dir: Path
) -> None:
    _, job_id = queue_upload(session_factory, data_dir, None)  # the upload has no file

    worker.process_next_job(session_factory, data_dir)

    job = read_job(session_factory, job_id)
    assert job.status == "failed"
    assert job.error_message == "The uploaded file is missing from storage."


def test_a_file_without_readable_entries_fails_the_job(
    session_factory: sessionmaker[Session], data_dir: Path
) -> None:
    text = '{"message": "no time"}\n' * 10
    upload_id, job_id = queue_upload(session_factory, data_dir, text)

    worker.process_next_job(session_factory, data_dir)

    job = read_job(session_factory, job_id)
    assert job.status == "failed"
    assert job.error_message is not None
    assert "No log entries could be read" in job.error_message
    assert "10 lines" in job.error_message
    assert read_upload(session_factory, upload_id).status == "failed"


def test_an_unexpected_error_hides_its_details_from_the_user(
    session_factory: sessionmaker[Session],
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def explode(_session: Session, _job: AnalysisJob, _data_dir: Path) -> None:
        raise RuntimeError("secret detail C:\\private\\path")

    monkeypatch.setattr(worker, "PIPELINE_STAGES", [("boom", explode)])
    _, job_id = queue_upload(session_factory, data_dir, None)

    handled = worker.process_next_job(session_factory, data_dir)

    assert handled is True  # the worker itself carries on
    job = read_job(session_factory, job_id)
    assert job.status == "failed"
    assert job.error_message == worker.UNEXPECTED_MESSAGE
    assert "secret" not in job.error_message


def test_each_stage_is_recorded_with_the_progress_so_far(
    session_factory: sessionmaker[Session],
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str | None, int]] = []

    def record(_session: Session, job: AnalysisJob, _data_dir: Path) -> None:
        seen.append((job.stage, job.progress))

    monkeypatch.setattr(worker, "PIPELINE_STAGES", [("first", record), ("second", record)])
    _, job_id = queue_upload(session_factory, data_dir, None)

    worker.process_next_job(session_factory, data_dir)

    assert seen == [("first", 0), ("second", 50)]
    assert read_job(session_factory, job_id).status == "completed"


# --- The thread ---


def test_the_worker_thread_runs_queued_jobs_and_stops(
    session_factory: sessionmaker[Session], data_dir: Path
) -> None:
    _, job_id = queue_upload(session_factory, data_dir, good_text(10))
    background = worker.Worker(session_factory, data_dir, poll_seconds=0.05)

    background.start()
    try:
        assert background.is_running
        assert wait_for(lambda: read_job(session_factory, job_id).status == "completed")
    finally:
        background.stop()

    assert not background.is_running


def test_starting_the_worker_fails_jobs_left_running_by_a_crash(
    session_factory: sessionmaker[Session], data_dir: Path
) -> None:
    _, job_id = queue_upload(session_factory, data_dir, good_text(10))
    with session_factory() as session:
        jobs.claim_next_job(session)  # now 'running', as if the server died in the middle
    background = worker.Worker(session_factory, data_dir, poll_seconds=0.05)

    background.start()
    background.stop()

    job = read_job(session_factory, job_id)
    assert job.status == "failed"
    assert job.error_message == jobs.INTERRUPTED_MESSAGE


def test_the_worker_loop_survives_an_error(
    session_factory: sessionmaker[Session],
    data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[int] = []

    def flaky(_factory: sessionmaker[Session], _data_dir: Path) -> bool:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return False

    monkeypatch.setattr(worker, "process_next_job", flaky)
    background = worker.Worker(session_factory, data_dir, poll_seconds=0.01)

    background.start()
    try:
        assert wait_for(lambda: len(calls) >= 3)  # it kept going after the first error
    finally:
        background.stop()
