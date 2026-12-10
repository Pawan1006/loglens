"""Jobs: the queue of work for the background worker.

A job's life:  queued -> running -> completed (or failed)

The queue is simply the analysis_jobs table. Because it lives in the database, waiting jobs
survive a restart of the server. These functions know nothing about threads or web requests,
so tests (and later the worker) can call them directly.
"""

from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.upload import Upload

# The possible values of AnalysisJob.status.
QUEUED = "queued"
RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"

# A job in one of these states is still "in progress".
ACTIVE_STATUSES = (QUEUED, RUNNING)

# Error messages are shortened to this many characters.
MAX_ERROR_CHARS = 1000

INTERRUPTED_MESSAGE = "The job was interrupted because the server stopped. Please run it again."


def utc_now() -> datetime:
    """The current time, with the UTC timezone."""
    return datetime.now(UTC)


def get_job(session: Session, job_id: int) -> AnalysisJob | None:
    """Find a job by id, or None."""
    return session.get(AnalysisJob, job_id)


def create_job(session: Session, upload_id: int, parameters: dict | None = None) -> AnalysisJob:
    """Queue an analysis for an upload.

    If the upload already has a job that is queued or running, that job is returned instead
    of creating a second one (so a double click does no harm).
    Raises ValueError if the upload does not exist.
    """
    if session.get(Upload, upload_id) is None:
        raise ValueError(f"Upload {upload_id} does not exist.")

    active = session.scalar(
        select(AnalysisJob)
        .where(AnalysisJob.upload_id == upload_id, AnalysisJob.status.in_(ACTIVE_STATUSES))
        .limit(1)
    )
    if active is not None:
        return active

    job = AnalysisJob(upload_id=upload_id, status=QUEUED, progress=0)
    # Set parameters only when there are some: None would be stored as the JSON text "null".
    if parameters is not None:
        job.parameters = parameters
    session.add(job)
    session.commit()
    return job


def claim_next_job(session: Session) -> AnalysisJob | None:
    """Take the oldest queued job and mark it as running. None if nothing is waiting.

    The UPDATE only succeeds while the job is still 'queued', so if two workers ever tried
    to take the same job, exactly one of them would win.
    """
    job_id = session.scalar(
        select(AnalysisJob.id)
        .where(AnalysisJob.status == QUEUED)
        .order_by(AnalysisJob.created_at, AnalysisJob.id)
        .limit(1)
    )
    if job_id is None:
        return None

    result = session.execute(
        update(AnalysisJob)
        .where(AnalysisJob.id == job_id, AnalysisJob.status == QUEUED)
        .values(status=RUNNING, started_at=utc_now(), progress=0, stage=None)
    )
    session.commit()
    if result.rowcount != 1:  # somebody else claimed it first
        return None

    job = session.get(AnalysisJob, job_id)
    if job is not None:
        session.refresh(job)  # make sure we see exactly what is in the database
    return job


def update_progress(session: Session, job_id: int, stage: str, progress: int) -> None:
    """Record which stage a running job is in and how far it has come (0-100).

    Ignored if the job is not running, so a late update cannot change a finished job.
    """
    job = session.get(AnalysisJob, job_id)
    if job is None or job.status != RUNNING:
        return
    job.stage = stage
    job.progress = max(0, min(100, progress))
    session.commit()


def complete_job(session: Session, job_id: int) -> None:
    """Mark a job as completed."""
    job = session.get(AnalysisJob, job_id)
    if job is None:
        return
    job.status = COMPLETED
    job.stage = "done"
    job.progress = 100
    job.finished_at = utc_now()
    session.commit()


def fail_job(session: Session, job_id: int, message: str) -> None:
    """Mark a job as failed. The stage and progress stay, so we can see where it stopped."""
    job = session.get(AnalysisJob, job_id)
    if job is None:
        return
    job.status = FAILED
    job.error_message = message[:MAX_ERROR_CHARS]
    job.finished_at = utc_now()
    session.commit()


def recover_stuck_jobs(session: Session) -> int:
    """Fail every job that is still 'running'. Call this once when the worker starts.

    There is only one worker, so a job that is 'running' while the worker is starting was
    left behind by a process that died. We do not retry it automatically: a job that crashes
    the server every time would otherwise loop forever. The user can run it again.
    Returns the number of jobs that were failed.
    """
    stuck = session.scalars(select(AnalysisJob).where(AnalysisJob.status == RUNNING)).all()
    for job in stuck:
        job.status = FAILED
        job.error_message = INTERRUPTED_MESSAGE
        job.finished_at = utc_now()
    session.commit()
    return len(stuck)
