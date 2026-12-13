"""Endpoints for uploading log files and reading upload records.

Every upload belongs to the visitor (the anonymous browser session) who made it. Nobody else
can read, analyze or delete it: for them it simply does not exist.
"""

from datetime import datetime
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.visitors import current_visitor, start_session
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.models import AnalysisJob, Upload, Visitor
from app.services import limits
from app.services.deletion import UploadBusyError, UploadNotFoundError, delete_upload
from app.services.ownership import owned_upload
from app.services.storage import EmptyFileError, FileTooLargeError, save_upload

router = APIRouter(prefix="/api/v1/uploads", tags=["uploads"])


# --- Errors specific to uploads (they use the same uniform JSON format as all errors) ---


class FileTooLarge(AppError):
    status_code = 413
    code = "FILE_TOO_LARGE"
    default_message = "The file is larger than the allowed upload size."


class EmptyUpload(AppError):
    status_code = 422
    code = "EMPTY_FILE"
    default_message = "The uploaded file is empty."


class InvalidTimezone(AppError):
    status_code = 422
    code = "INVALID_TIMEZONE"
    default_message = "Unknown timezone. Use a name like 'UTC' or 'Asia/Kolkata'."


class UploadNotFound(AppError):
    status_code = 404
    code = "UPLOAD_NOT_FOUND"
    default_message = "No upload with this id."


class UploadBusy(AppError):
    status_code = 409
    code = "UPLOAD_BUSY"
    default_message = "This upload is still being analyzed. Wait until it finishes, then try again."


class UploadLimitReached(AppError):
    status_code = 409
    code = "UPLOAD_LIMIT_REACHED"
    default_message = (
        "You have reached the limit of uploads. Delete an upload you no longer need, "
        "then try again."
    )


# --- What the API returns ---


class UploadResponse(BaseModel):
    """The public view of an upload. Note: no stored_path, the server's folders stay private."""

    model_config = ConfigDict(from_attributes=True)  # lets Pydantic read a database object

    id: int
    filename: str
    size_bytes: int
    sha256: str
    format: str | None
    source_timezone: str
    status: str
    created_at: datetime


class LatestJob(BaseModel):
    """A short view of the newest analysis of an upload."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    status: str  # queued, running, completed or failed
    finished_at: datetime | None


class UploadListItem(UploadResponse):
    """An upload in the list, with its newest analysis (None if it was never analyzed)."""

    latest_job: LatestJob | None = None


def check_timezone(name: str) -> None:
    """Raise InvalidTimezone unless the name is a real timezone (e.g. 'Asia/Kolkata')."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise InvalidTimezone from None


# --- Endpoints ---
# These are plain "def" (not "async def") on purpose: they do blocking file and database
# work, so FastAPI runs them in a worker thread and the server stays responsive.


@router.post("", response_model=UploadResponse, status_code=201)
def create_upload(
    file: Annotated[UploadFile, File(description="The log file (LOG, TXT, JSON or CSV).")],
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
    source_timezone: Annotated[str, Form()] = "UTC",
) -> Upload:
    """Save an uploaded log file and record it (status 201).

    source_timezone is the timezone of timestamps that have none (used when parsing).

    The upload belongs to the visitor of this browser. A browser without a session gets one
    here (a cookie is set). Sending the exact same file with the same source_timezone again
    does not store a second copy: the visitor's existing record is returned with status 200.
    """
    # Check the cheap things first, so a bad request leaves nothing on disk.
    check_timezone(source_timezone)

    try:
        stored = save_upload(
            file.file, file.filename, settings.data_dir, settings.max_upload_size_bytes
        )
    except FileTooLargeError:
        raise FileTooLarge from None
    except EmptyFileError:
        raise EmptyUpload from None

    # Same bytes and same timezone as an earlier upload of THIS visitor? Keep only the first
    # copy. Other visitors' uploads are never looked at: that would leak that they exist.
    if visitor is not None:
        existing = db.scalar(
            select(Upload)
            .where(
                Upload.visitor_id == visitor.id,
                Upload.sha256 == stored.sha256,
                Upload.source_timezone == source_timezone,
            )
            .order_by(Upload.id)
            .limit(1)
        )
        if existing is not None:
            (settings.data_dir / stored.relative_path).unlink(missing_ok=True)
            response.status_code = 200  # "already have it", not "created"
            return existing
        # A new file would be stored from here on: check the visitor's limit first.
        if limits.count_uploads(db, visitor) >= limits.MAX_UPLOADS_PER_VISITOR:
            (settings.data_dir / stored.relative_path).unlink(missing_ok=True)
            raise UploadLimitReached

    try:
        if visitor is None:
            # The new visitor and the first upload are saved together, by the commit below.
            visitor = start_session(db, response, settings)
        upload = Upload(
            visitor_id=visitor.id,
            filename=stored.filename,
            stored_path=stored.relative_path,
            size_bytes=stored.size_bytes,
            sha256=stored.sha256,
            source_timezone=source_timezone,
        )
        db.add(upload)
        db.commit()
    except Exception:
        # The row could not be saved, so do not leave an unreferenced file on disk.
        (settings.data_dir / stored.relative_path).unlink(missing_ok=True)
        raise
    return upload


@router.get("/{upload_id}", response_model=UploadResponse)
def get_upload(
    upload_id: int,
    db: Annotated[Session, Depends(get_db)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
) -> Upload:
    """Return one of your upload records (another visitor's upload is "not found")."""
    upload = owned_upload(db, visitor, upload_id)
    if upload is None:
        raise UploadNotFound
    return upload


@router.get("", response_model=list[UploadListItem])
def list_uploads(
    db: Annotated[Session, Depends(get_db)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[UploadListItem]:
    """Return YOUR upload records, newest first, each with its newest analysis.

    Use limit and offset to page through them.
    """
    if visitor is None:
        return []
    query = (
        select(Upload)
        .where(Upload.visitor_id == visitor.id)
        .order_by(Upload.id.desc())
        .limit(limit)
        .offset(offset)
    )
    uploads = list(db.scalars(query))

    # One query for the jobs of all these uploads, newest first, instead of one query per row.
    latest: dict[int, AnalysisJob] = {}
    if uploads:
        job_query = (
            select(AnalysisJob)
            .where(AnalysisJob.upload_id.in_([upload.id for upload in uploads]))
            .order_by(AnalysisJob.id.desc())
        )
        for job in db.scalars(job_query):
            latest.setdefault(job.upload_id, job)  # the first one seen is the newest

    items = []
    for upload in uploads:
        item = UploadListItem.model_validate(upload)
        job = latest.get(upload.id)
        item.latest_job = None if job is None else LatestJob.model_validate(job)
        items.append(item)
    return items


@router.delete("/{upload_id}", status_code=204)
def remove_upload(
    upload_id: int,
    db: Annotated[Session, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
) -> None:
    """Delete one of your uploads with all its results and files (status 204).

    This cannot be undone. It is refused (409) while an analysis of the upload is queued or
    running. Another visitor's upload is "not found".
    """
    if owned_upload(db, visitor, upload_id) is None:
        raise UploadNotFound

    try:
        delete_upload(db, upload_id, settings.data_dir)
    except UploadNotFoundError:
        raise UploadNotFound from None
    except UploadBusyError:
        raise UploadBusy from None
