"""Incident evidence: query the database and hand the numbers to the pure evidence builders."""

from datetime import datetime, timedelta

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from app.correlation.evidence import (
    CLUSTER_MARGIN_WINDOWS,
    MIN_CLUSTER_SHARE,
    ClusterCount,
    ClusterInfo,
    ProblemCount,
    build_evidence,
)
from app.correlation.grouping import AnomalyPoint
from app.correlation.traces import TraceEntry, summarize_traces
from app.db.models.analysis_job import AnalysisJob
from app.db.models.cluster_template import ClusterTemplate
from app.db.models.error_cluster import ErrorCluster
from app.db.models.incident import Incident
from app.db.models.incident_cluster import IncidentCluster
from app.db.models.log_entry import LogEntry
from app.services.clusters import PROBLEM_LEVELS, as_utc

UNKNOWN_SERVICE = "(unknown)"

# At most this many warning/error entries with a trace id are read per incident. A safety
# limit: the earliest entries are kept, and the evidence says when it had to cut.
MAX_TRACE_ENTRIES = 50_000


def read_cluster_infos(session: Session, job_id: int) -> list[ClusterInfo]:
    """The error clusters of a job."""
    query = select(ErrorCluster.id, ErrorCluster.representative_text, ErrorCluster.size).where(
        ErrorCluster.job_id == job_id
    )
    return [ClusterInfo(*row) for row in session.execute(query)]


def read_problem_counts(
    session: Session, upload_id: int, low: datetime, high: datetime
) -> list[ProblemCount]:
    """Warning/error entries per service between low and high."""
    query = (
        select(LogEntry.service, func.count(LogEntry.id), func.min(LogEntry.timestamp))
        .where(
            LogEntry.upload_id == upload_id,
            LogEntry.level.in_(PROBLEM_LEVELS),
            LogEntry.timestamp >= low,
            LogEntry.timestamp <= high,
        )
        .group_by(LogEntry.service)
    )
    return [
        ProblemCount(service or UNKNOWN_SERVICE, count, as_utc(first))
        for service, count, first in session.execute(query)
    ]


def read_cluster_counts(
    session: Session, job: AnalysisJob, low: datetime, high: datetime
) -> list[ClusterCount]:
    """Warning/error entries per cluster and service between low and high."""
    query = (
        select(
            ClusterTemplate.cluster_id,
            LogEntry.service,
            func.count(LogEntry.id),
            func.min(LogEntry.timestamp),
        )
        .select_from(ClusterTemplate)
        .join(LogEntry, LogEntry.template_id == ClusterTemplate.template_id)
        .join(ErrorCluster, ErrorCluster.id == ClusterTemplate.cluster_id)
        .where(
            ErrorCluster.job_id == job.id,
            LogEntry.upload_id == job.upload_id,
            LogEntry.level.in_(PROBLEM_LEVELS),
            LogEntry.timestamp >= low,
            LogEntry.timestamp <= high,
        )
        .group_by(ClusterTemplate.cluster_id, LogEntry.service)
    )
    return [
        ClusterCount(cluster_id, service or UNKNOWN_SERVICE, count, as_utc(first))
        for cluster_id, service, count, first in session.execute(query)
    ]


def read_trace_entries(
    session: Session, upload_id: int, low: datetime, high: datetime
) -> tuple[list[TraceEntry], bool]:
    """Warning/error entries that have a trace id, earliest first.

    The second value says whether there were more than MAX_TRACE_ENTRIES (the rest is cut).
    """
    query = (
        select(LogEntry.trace_id, LogEntry.service, LogEntry.timestamp, LogEntry.id)
        .where(
            LogEntry.upload_id == upload_id,
            LogEntry.trace_id.is_not(None),
            LogEntry.level.in_(PROBLEM_LEVELS),
            LogEntry.timestamp >= low,
            LogEntry.timestamp <= high,
        )
        .order_by(LogEntry.timestamp, LogEntry.id)
        .limit(MAX_TRACE_ENTRIES + 1)  # one more than we keep, to know if we cut
    )
    rows = session.execute(query).all()
    truncated = len(rows) > MAX_TRACE_ENTRIES
    entries = [
        TraceEntry(trace_id, service or UNKNOWN_SERVICE, timestamp, entry_id)
        for trace_id, service, timestamp, entry_id in rows[:MAX_TRACE_ENTRIES]
    ]
    return entries, truncated


def attach_evidence(
    session: Session,
    job: AnalysisJob,
    incident: Incident,
    anomalies: list[AnomalyPoint],
    window_seconds: int,
    cluster_infos: list[ClusterInfo],
) -> None:
    """Fill the incident's evidence and link the clusters that belong to it."""
    margin = timedelta(seconds=window_seconds * CLUSTER_MARGIN_WINDOWS)
    low = incident.start_time - margin
    high = incident.end_time + margin

    evidence = build_evidence(
        anomalies,
        read_problem_counts(session, job.upload_id, low, high),
        read_cluster_counts(session, job, low, high),
        cluster_infos,
        low,
        high,
        settings={
            "window_seconds": window_seconds,
            "cluster_margin_windows": CLUSTER_MARGIN_WINDOWS,
            "min_cluster_share": MIN_CLUSTER_SHARE,
        },
    )
    trace_entries, truncated = read_trace_entries(session, job.upload_id, low, high)
    # A new dict is assigned (not changed in place), so the JSON column is saved.
    incident.evidence = {**evidence.data, "traces": summarize_traces(trace_entries, truncated)}

    if evidence.cluster_ids:
        links = [{"incident_id": incident.id, "cluster_id": id_} for id_ in evidence.cluster_ids]
        session.execute(insert(IncidentCluster), links)
