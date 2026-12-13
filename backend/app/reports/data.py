"""Collect everything a report needs from the database.

The report reuses the functions behind the API endpoints (incident detail, explanation and
timeline). A report and the dashboard are therefore built by the same code and cannot disagree.

Nothing here calls the AI model. A report only shows an AI paragraph that was already stored.
"""

from collections import Counter
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.explanations import ExplanationResponse, rule_based_explanation
from app.api.jobs import JobNotFound
from app.api.results import (
    IncidentDetail,
    Timeline,
    TimelinePoint,
    incident_detail,
    load_incidents,
    timeline_of,
)
from app.core.errors import AppError
from app.db.models import AnalysisJob, Upload

# A report lists at most this many incidents (earliest first) and says so if it cuts.
MAX_INCIDENTS = 50


class ReportNotReady(AppError):
    status_code = 409  # "conflict": the job exists but is in the wrong state for this request
    code = "REPORT_NOT_READY"
    default_message = "The analysis is not completed, so there is no report for it."


class UploadInfo(BaseModel):
    filename: str
    format: str | None
    source_timezone: str
    sha256: str


class JobInfo(BaseModel):
    id: int
    window_seconds: int | None
    created_at: datetime
    finished_at: datetime | None


class Summary(BaseModel):
    entries: int  # log entries counted in all windows
    windows: int
    anomalies: int
    incidents: int  # all incidents of the job, also those cut from the report
    first_window: datetime | None
    last_window_end: datetime | None


class ReportIncident(BaseModel):
    """One incident: its ranked hypotheses, and the explanation shown in the dashboard."""

    detail: IncidentDetail
    explanation: ExplanationResponse


class ReportData(BaseModel):
    generated_at: datetime
    upload: UploadInfo
    job: JobInfo
    summary: Summary
    timeline: Timeline
    incidents: list[ReportIncident]  # at most MAX_INCIDENTS, earliest first

    def incidents_omitted(self) -> int:
        """How many incidents are not in this report because of the cap."""
        return self.summary.incidents - len(self.incidents)

    def windows_of_interest(self) -> list[tuple[TimelinePoint, int]]:
        """Windows with errors or anomalies, earliest first, with their number of anomalies."""
        per_window = Counter(anomaly.window_start for anomaly in self.timeline.anomalies)
        return [
            (point, per_window[point.window_start])
            for point in self.timeline.points
            if point.error_count > 0 or per_window[point.window_start] > 0
        ]

    def to_json(self) -> str:
        """The whole report as JSON, for other programs."""
        return self.model_dump_json(indent=2)


def build_report(db: Session, job_id: int, generated_at: datetime | None = None) -> ReportData:
    """Build the report of a completed job.

    Raises JobNotFound for an unknown job and ReportNotReady if the job is not completed.
    `generated_at` is only a parameter so tests can fix the time.
    """
    job = db.get(AnalysisJob, job_id)
    if job is None:
        raise JobNotFound
    if job.status != "completed":
        raise ReportNotReady
    upload = db.get(Upload, job.upload_id)
    if upload is None:  # cannot happen while uploads are never deleted
        raise JobNotFound

    timeline = timeline_of(db, job_id)
    points = timeline.points
    step = timedelta(seconds=timeline.window_seconds or 0)
    all_incidents = load_incidents(db, job_id)

    summary = Summary(
        entries=sum(point.entry_count for point in points),
        windows=len(points),
        anomalies=len(timeline.anomalies),
        incidents=len(all_incidents),
        first_window=points[0].window_start if points else None,
        last_window_end=points[-1].window_start + step if points else None,
    )
    incidents = [
        ReportIncident(
            detail=incident_detail(db, row),
            explanation=rule_based_explanation(db, row.id),
        )
        for row in all_incidents[:MAX_INCIDENTS]
    ]
    return ReportData(
        generated_at=generated_at or datetime.now(UTC),
        upload=UploadInfo(
            filename=upload.filename,
            format=upload.format,
            source_timezone=upload.source_timezone,
            sha256=upload.sha256,
        ),
        job=JobInfo(
            id=job.id,
            window_seconds=timeline.window_seconds,
            created_at=job.created_at,
            finished_at=job.finished_at,
        ),
        summary=summary,
        timeline=timeline,
        incidents=incidents,
    )
