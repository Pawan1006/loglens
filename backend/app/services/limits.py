"""Per-visitor limits, so that one visitor cannot fill the disk or hog the single worker.

The worker runs one analysis at a time. Without a limit, a single visitor could queue dozens
of analyses and make everybody else wait. The numbers are plain constants: change them here.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AnalysisJob, Upload, Visitor
from app.services.jobs import ACTIVE_STATUSES

MAX_UPLOADS_PER_VISITOR = 20
MAX_ACTIVE_JOBS_PER_VISITOR = 2  # queued or running at the same time


def count_uploads(session: Session, visitor: Visitor) -> int:
    """How many uploads this visitor has."""
    query = select(func.count()).select_from(Upload).where(Upload.visitor_id == visitor.id)
    return session.scalar(query) or 0


def count_active_jobs(session: Session, visitor: Visitor) -> int:
    """How many of this visitor's analyses are waiting or running."""
    query = (
        select(func.count())
        .select_from(AnalysisJob)
        .join(Upload, Upload.id == AnalysisJob.upload_id)
        .where(Upload.visitor_id == visitor.id, AnalysisJob.status.in_(list(ACTIVE_STATUSES)))
    )
    return session.scalar(query) or 0


def has_active_job(session: Session, upload_id: int) -> bool:
    """True if this upload already has a waiting or running analysis."""
    query = (
        select(func.count())
        .select_from(AnalysisJob)
        .where(AnalysisJob.upload_id == upload_id, AnalysisJob.status.in_(list(ACTIVE_STATUSES)))
    )
    return (session.scalar(query) or 0) > 0
