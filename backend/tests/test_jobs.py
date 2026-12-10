"""Tests for the job queue service."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

# Importing the models package makes sure every table is known to Base.
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models.analysis_job import AnalysisJob
from app.db.models.upload import Upload
from app.db.session import create_db_engine, create_session_factory
from app.services import jobs


@pytest.fixture
def session(tmp_path: Path) -> Iterator[Session]:
    """A session on a fresh SQLite file with all tables created."""
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'jobs.db').as_posix()}")
    Base.metadata.create_all(engine)
    with create_session_factory(engine)() as db_session:
        yield db_session
    engine.dispose()


def make_upload(session: Session) -> Upload:
    """Add an upload row, like the upload endpoint does."""
    upload = Upload(
        filename="test.log",
        stored_path="uploads/test.upload",
        size_bytes=1,
        sha256="0" * 64,
    )
    session.add(upload)
    session.commit()
    return upload


def test_create_job_queues_a_job(session: Session) -> None:
    upload = make_upload(session)

    job = jobs.create_job(session, upload.id, parameters={"window_seconds": 60})

    assert job.upload_id == upload.id
    assert job.status == "queued"
    assert job.progress == 0
    assert job.stage is None
    assert job.started_at is None
    assert job.finished_at is None
    assert job.parameters == {"window_seconds": 60}
    assert job.created_at is not None


def test_creating_a_job_twice_returns_the_active_job(session: Session) -> None:
    upload = make_upload(session)
    first = jobs.create_job(session, upload.id)

    second = jobs.create_job(session, upload.id)

    assert second.id == first.id
    assert len(session.scalars(select(AnalysisJob)).all()) == 1


def test_a_new_job_can_be_created_after_the_old_one_finished(session: Session) -> None:
    upload = make_upload(session)
    first = jobs.create_job(session, upload.id)
    jobs.claim_next_job(session)
    jobs.complete_job(session, first.id)

    second = jobs.create_job(session, upload.id)

    assert second.id != first.id
    assert second.status == "queued"


def test_creating_a_job_for_a_missing_upload_is_an_error(session: Session) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        jobs.create_job(session, 999)


def test_claim_takes_the_oldest_queued_job_first(session: Session) -> None:
    first = jobs.create_job(session, make_upload(session).id)
    second = jobs.create_job(session, make_upload(session).id)

    claimed_first = jobs.claim_next_job(session)
    claimed_second = jobs.claim_next_job(session)
    nothing_left = jobs.claim_next_job(session)

    assert claimed_first is not None
    assert claimed_first.id == first.id
    assert claimed_first.status == "running"
    assert claimed_first.started_at is not None
    assert claimed_second is not None
    assert claimed_second.id == second.id
    assert nothing_left is None


def test_claim_with_an_empty_queue_gives_none(session: Session) -> None:
    assert jobs.claim_next_job(session) is None


def test_progress_is_recorded_and_kept_between_0_and_100(session: Session) -> None:
    job = jobs.create_job(session, make_upload(session).id)
    jobs.claim_next_job(session)

    jobs.update_progress(session, job.id, "parsing", 40)
    session.refresh(job)
    assert (job.stage, job.progress) == ("parsing", 40)

    jobs.update_progress(session, job.id, "parsing", 150)
    session.refresh(job)
    assert job.progress == 100

    jobs.update_progress(session, job.id, "parsing", -5)
    session.refresh(job)
    assert job.progress == 0


def test_progress_is_ignored_unless_the_job_is_running(session: Session) -> None:
    job = jobs.create_job(session, make_upload(session).id)

    jobs.update_progress(session, job.id, "parsing", 40)  # still queued
    session.refresh(job)
    assert (job.stage, job.progress) == (None, 0)

    jobs.claim_next_job(session)
    jobs.complete_job(session, job.id)
    jobs.update_progress(session, job.id, "parsing", 40)  # already completed
    session.refresh(job)
    assert (job.stage, job.progress) == ("done", 100)


def test_complete_job(session: Session) -> None:
    job = jobs.create_job(session, make_upload(session).id)
    jobs.claim_next_job(session)

    jobs.complete_job(session, job.id)

    session.refresh(job)
    assert job.status == "completed"
    assert (job.stage, job.progress) == ("done", 100)
    assert job.started_at is not None
    assert job.finished_at is not None
    assert job.error_message is None


def test_fail_job_keeps_the_stage_and_cuts_long_messages(session: Session) -> None:
    job = jobs.create_job(session, make_upload(session).id)
    jobs.claim_next_job(session)
    jobs.update_progress(session, job.id, "parsing", 30)

    jobs.fail_job(session, job.id, "x" * 2000)

    session.refresh(job)
    assert job.status == "failed"
    assert (job.stage, job.progress) == ("parsing", 30)  # shows where it stopped
    assert job.error_message == "x" * 1000
    assert job.finished_at is not None


def test_recover_fails_only_the_jobs_that_were_running(session: Session) -> None:
    running = jobs.create_job(session, make_upload(session).id)
    jobs.claim_next_job(session)  # running
    finished = jobs.create_job(session, make_upload(session).id)
    jobs.claim_next_job(session)
    jobs.complete_job(session, finished.id)  # completed
    waiting = jobs.create_job(session, make_upload(session).id)  # still queued

    count = jobs.recover_stuck_jobs(session)

    assert count == 1
    for job in (running, finished, waiting):
        session.refresh(job)
    assert running.status == "failed"
    assert running.error_message == jobs.INTERRUPTED_MESSAGE
    assert finished.status == "completed"
    assert waiting.status == "queued"


def test_get_job_for_a_missing_id_gives_none(session: Session) -> None:
    assert jobs.get_job(session, 12345) is None
