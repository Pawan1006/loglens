"""Who owns what: an upload belongs to a visitor, a job to an upload, an incident to a job.

These functions return None both when the item does not exist AND when it belongs to somebody
else. The API turns None into "not found" in both cases, so nobody can find out that another
person's data exists.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AnalysisJob, Incident, Upload, Visitor


def owned_upload(session: Session, visitor: Visitor | None, upload_id: int) -> Upload | None:
    """The upload, only if it belongs to this visitor."""
    if visitor is None:
        return None
    query = select(Upload).where(Upload.id == upload_id, Upload.visitor_id == visitor.id)
    return session.scalar(query)


def owned_job(session: Session, visitor: Visitor | None, job_id: int) -> AnalysisJob | None:
    """The job, only if its upload belongs to this visitor."""
    if visitor is None:
        return None
    query = (
        select(AnalysisJob)
        .join(Upload, Upload.id == AnalysisJob.upload_id)
        .where(AnalysisJob.id == job_id, Upload.visitor_id == visitor.id)
    )
    return session.scalar(query)


def owned_incident(session: Session, visitor: Visitor | None, incident_id: int) -> Incident | None:
    """The incident, only if its job's upload belongs to this visitor."""
    if visitor is None:
        return None
    query = (
        select(Incident)
        .join(AnalysisJob, AnalysisJob.id == Incident.job_id)
        .join(Upload, Upload.id == AnalysisJob.upload_id)
        .where(Incident.id == incident_id, Upload.visitor_id == visitor.id)
    )
    return session.scalar(query)
