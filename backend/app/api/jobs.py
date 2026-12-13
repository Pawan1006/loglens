"""Endpoints for starting an analysis and following its progress.

A job belongs to the upload it analyzes, and so to the visitor who owns that upload.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.uploads import UploadNotFound
from app.api.visitors import current_visitor
from app.core.errors import AppError
from app.db.models import Visitor
from app.db.models.analysis_job import AnalysisJob
from app.features.windows import DEFAULT_WINDOW_SECONDS, MAX_WINDOW_SECONDS, MIN_WINDOW_SECONDS
from app.services import limits
from app.services.jobs import create_job
from app.services.ownership import owned_job, owned_upload

router = APIRouter(prefix="/api/v1", tags=["jobs"])


class JobNotFound(AppError):
    status_code = 404
    code = "JOB_NOT_FOUND"
    default_message = "No job with this id."


class TooManyAnalyses(AppError):
    status_code = 429
    code = "TOO_MANY_ANALYSES"
    default_message = (
        "You already have analyses waiting or running. Wait for one to finish, then try again."
    )


class AnalyzeRequest(BaseModel):
    """Optional settings for an analysis. Sending no body at all means "use the defaults"."""

    window_seconds: int = Field(
        default=DEFAULT_WINDOW_SECONDS,
        ge=MIN_WINDOW_SECONDS,
        le=MAX_WINDOW_SECONDS,
        description="Size of the time windows used to count log entries, in seconds.",
    )


class JobResponse(BaseModel):
    """The public view of a job: what the dashboard needs to show progress."""

    model_config = ConfigDict(from_attributes=True)  # lets Pydantic read a database object

    id: int
    upload_id: int
    status: str  # queued, running, completed or failed
    stage: str | None
    progress: int  # 0 to 100
    error_message: str | None  # a readable message, only when the job failed
    parameters: dict | None  # the settings of this run (filled in completely once it starts)
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


@router.post("/uploads/{upload_id}/analyze", response_model=JobResponse, status_code=202)
def analyze_upload(
    upload_id: int,
    db: Annotated[Session, Depends(get_db)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
    options: AnalyzeRequest | None = None,
) -> AnalysisJob:
    """Queue an analysis of one of your uploads (status 202: accepted, the work happens later).

    If the upload already has a queued or running job, that job is returned instead, and
    the options of this request are ignored.
    """
    if owned_upload(db, visitor, upload_id) is None:
        raise UploadNotFound

    # Asking again for an upload that already has a waiting or running job returns that job,
    # so only a really new analysis counts against the limit.
    if (
        visitor is not None
        and not limits.has_active_job(db, upload_id)
        and limits.count_active_jobs(db, visitor) >= limits.MAX_ACTIVE_JOBS_PER_VISITOR
    ):
        raise TooManyAnalyses

    parameters = None if options is None else {"window_seconds": options.window_seconds}
    return create_job(db, upload_id, parameters)


@router.get("/jobs/{job_id}", response_model=JobResponse)
def get_job(
    job_id: int,
    db: Annotated[Session, Depends(get_db)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
) -> AnalysisJob:
    """Return one of your jobs, for example to show its progress."""
    job = owned_job(db, visitor, job_id)
    if job is None:
        raise JobNotFound
    return job


@router.get("/uploads/{upload_id}/jobs", response_model=list[JobResponse])
def list_jobs_of_upload(
    upload_id: int,
    db: Annotated[Session, Depends(get_db)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
) -> list[AnalysisJob]:
    """Return every job of one of your uploads, newest first."""
    if owned_upload(db, visitor, upload_id) is None:
        raise UploadNotFound
    query = select(AnalysisJob).where(AnalysisJob.upload_id == upload_id)
    return list(db.scalars(query.order_by(AnalysisJob.id.desc())))
