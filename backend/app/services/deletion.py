"""Deleting an upload and everything that was made from it.

The database does most of the work: every table that belongs to an upload (or to one of its
jobs) is linked with ON DELETE CASCADE, so deleting the upload row removes its jobs, log
entries, templates, windows, anomalies, clusters, incidents, hypotheses and AI paragraphs.
What the database cannot remove is the files on disk. That is the job of this module.

Like the other services, it knows nothing about web requests.
"""

import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AnalysisJob, Report, Upload
from app.services.jobs import ACTIVE_STATUSES
from app.services.storage import StorageError, resolve_stored_path

logger = logging.getLogger(__name__)


class UploadNotFoundError(Exception):
    """There is no upload with this id."""


class UploadBusyError(Exception):
    """A job of this upload is still queued or running, so it cannot be deleted now."""


def remove_stored_file(data_dir: Path, relative_path: str) -> None:
    """Delete one file inside the data folder. Never raises.

    The path goes through resolve_stored_path, so a bad value in the database (for example
    "../secret.txt") is refused instead of followed. A file that is already gone is fine.
    """
    try:
        resolve_stored_path(data_dir, relative_path).unlink(missing_ok=True)
    except (StorageError, OSError) as error:
        # The database rows are already deleted, so do not fail the whole request.
        logger.warning("Could not remove a stored file (%s).", type(error).__name__)


def delete_upload(session: Session, upload_id: int, data_dir: Path) -> None:
    """Delete an upload with all its results and files.

    Raises UploadNotFoundError if there is no such upload, and UploadBusyError if one of its
    jobs is queued or running (nothing is deleted in either case).
    """
    upload = session.get(Upload, upload_id)
    if upload is None:
        raise UploadNotFoundError

    busy_job = session.scalar(
        select(AnalysisJob.id)
        .where(AnalysisJob.upload_id == upload_id, AnalysisJob.status.in_(ACTIVE_STATUSES))
        .limit(1)
    )
    if busy_job is not None:
        raise UploadBusyError

    # Write down every file first: once the rows are gone, nothing tells us where they were.
    files = [upload.stored_path]
    files += session.scalars(
        select(Report.file_path)
        .join(AnalysisJob, Report.job_id == AnalysisJob.id)
        .where(AnalysisJob.upload_id == upload_id)
    )

    # One delete. The database removes everything that belongs to this upload.
    session.delete(upload)
    session.commit()

    for relative_path in files:
        remove_stored_file(data_dir, relative_path)
