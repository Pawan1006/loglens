"""Read-only endpoints for what an analysis found: incidents, hypotheses and the timeline."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.explanations import IncidentNotFound
from app.api.jobs import JobNotFound
from app.db.models import AnalysisJob, Anomaly, Hypothesis, Incident, MetricWindow

router = APIRouter(prefix="/api/v1", tags=["results"])


# --- What the API returns ---


class TopHypothesis(BaseModel):
    service: str
    confidence: str
    score: float


class IncidentSummary(BaseModel):
    """One line of the incident list."""

    id: int
    title: str
    severity: str
    start_time: datetime
    end_time: datetime
    affected_services: list[str]
    top_hypothesis: TopHypothesis | None  # None if the ranking produced nothing


class SignalOut(BaseModel):
    """One piece of evidence behind a hypothesis score."""

    signal: str
    value: float
    weight: float
    contribution: float
    detail: str = ""


class HypothesisOut(BaseModel):
    rank: int  # 1 is the most likely guess
    service: str
    description: str
    score: float
    confidence: str
    signals: list[SignalOut]


class IncidentDetail(BaseModel):
    id: int
    job_id: int
    title: str
    severity: str
    start_time: datetime
    end_time: datetime
    affected_services: list[str]
    hypotheses: list[HypothesisOut]  # best first
    evidence: dict[str, Any]  # who showed trouble first, error groups, trace order


class TimelinePoint(BaseModel):
    """All services together, for one time window."""

    window_start: datetime
    entry_count: int
    error_count: int
    warning_count: int


class AnomalyOut(BaseModel):
    service: str
    metric: str
    window_start: datetime
    window_end: datetime
    observed_value: float
    baseline_value: float
    score: float
    severity: str
    detector: str


class IncidentSpan(BaseModel):
    id: int
    title: str
    severity: str
    start_time: datetime
    end_time: datetime


class Timeline(BaseModel):
    job_id: int
    window_seconds: int | None  # None if the job has no windows (yet)
    points: list[TimelinePoint]
    anomalies: list[AnomalyOut]
    incidents: list[IncidentSpan]


# --- Helpers ---


def hypothesis_out(row: Hypothesis) -> HypothesisOut:
    """A stored hypothesis, with the column root_cause_service shown as 'service'."""
    return HypothesisOut(
        rank=row.rank,
        service=row.root_cause_service,
        description=row.description,
        score=row.score,
        confidence=row.confidence,
        signals=[SignalOut.model_validate(signal) for signal in row.evidence or []],
    )


def load_incidents(db: Session, job_id: int) -> list[Incident]:
    query = select(Incident).where(Incident.job_id == job_id)
    return list(db.scalars(query.order_by(Incident.start_time, Incident.id)))


# --- Endpoints ---


@router.get("/jobs/{job_id}/incidents", response_model=list[IncidentSummary])
def list_incidents(job_id: int, db: Annotated[Session, Depends(get_db)]) -> list[IncidentSummary]:
    """The incidents found in a job, earliest first (empty while the job is still running)."""
    if db.get(AnalysisJob, job_id) is None:
        raise JobNotFound
    incidents = load_incidents(db, job_id)

    # One query for all the top hypotheses, instead of one query per incident.
    tops: dict[int, Hypothesis] = {}
    if incidents:
        ids = [incident.id for incident in incidents]
        query = select(Hypothesis).where(Hypothesis.incident_id.in_(ids), Hypothesis.rank == 1)
        tops = {row.incident_id: row for row in db.scalars(query)}

    return [
        IncidentSummary(
            id=incident.id,
            title=incident.title,
            severity=incident.severity,
            start_time=incident.start_time,
            end_time=incident.end_time,
            affected_services=list(incident.affected_services or []),
            top_hypothesis=(
                None
                if incident.id not in tops
                else TopHypothesis(
                    service=tops[incident.id].root_cause_service,
                    confidence=tops[incident.id].confidence,
                    score=tops[incident.id].score,
                )
            ),
        )
        for incident in incidents
    ]


@router.get("/incidents/{incident_id}", response_model=IncidentDetail)
def get_incident(incident_id: int, db: Annotated[Session, Depends(get_db)]) -> IncidentDetail:
    """One incident with all its ranked hypotheses and the evidence behind them."""
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise IncidentNotFound
    query = select(Hypothesis).where(Hypothesis.incident_id == incident_id)
    rows = list(db.scalars(query.order_by(Hypothesis.rank)))
    return IncidentDetail(
        id=incident.id,
        job_id=incident.job_id,
        title=incident.title,
        severity=incident.severity,
        start_time=incident.start_time,
        end_time=incident.end_time,
        affected_services=list(incident.affected_services or []),
        hypotheses=[hypothesis_out(row) for row in rows],
        evidence=incident.evidence or {},
    )


@router.get("/jobs/{job_id}/timeline", response_model=Timeline)
def get_timeline(job_id: int, db: Annotated[Session, Depends(get_db)]) -> Timeline:
    """The data for the timeline chart: counts per window, anomalies and incident time ranges."""
    if db.get(AnalysisJob, job_id) is None:
        raise JobNotFound

    # Add the services together, one row per time window.
    sums = (
        select(
            MetricWindow.window_start,
            func.sum(MetricWindow.entry_count),
            func.sum(MetricWindow.error_count),
            func.sum(MetricWindow.warning_count),
        )
        .where(MetricWindow.job_id == job_id)
        .group_by(MetricWindow.window_start)
        .order_by(MetricWindow.window_start)
    )
    points = [
        TimelinePoint(
            window_start=start,
            entry_count=int(entries),
            error_count=int(errors),
            warning_count=int(warnings),
        )
        for start, entries, errors, warnings in db.execute(sums)
    ]

    window_seconds = db.scalar(
        select(MetricWindow.window_seconds).where(MetricWindow.job_id == job_id).limit(1)
    )
    anomaly_query = select(Anomaly).where(Anomaly.job_id == job_id)
    anomalies = db.scalars(
        anomaly_query.order_by(Anomaly.window_start, Anomaly.service, Anomaly.metric)
    )

    return Timeline(
        job_id=job_id,
        window_seconds=window_seconds,
        points=points,
        anomalies=[
            AnomalyOut(
                service=row.service,
                metric=row.metric,
                window_start=row.window_start,
                window_end=row.window_end,
                observed_value=row.observed_value,
                baseline_value=row.baseline_value,
                score=row.score,
                severity=row.severity,
                detector=row.detector,
            )
            for row in anomalies
        ],
        incidents=[
            IncidentSpan(
                id=incident.id,
                title=incident.title,
                severity=incident.severity,
                start_time=incident.start_time,
                end_time=incident.end_time,
            )
            for incident in load_incidents(db, job_id)
        ],
    )
