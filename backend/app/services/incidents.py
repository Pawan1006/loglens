"""Incidents: group anomalies that happened close together and store them."""

from datetime import timedelta

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.correlation.grouping import (
    AnomalyPoint,
    group_anomalies,
    highest_severity,
    make_title,
    services_in_order,
)
from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly
from app.db.models.incident import Incident
from app.db.models.incident_anomaly import IncidentAnomaly
from app.services.incident_evidence import attach_evidence, read_cluster_infos

# Anomalies belong to the same incident when the gap between them is at most this many
# windows. An untuned starting value.
MAX_GAP_WINDOWS = 3

# Used only when a job has no recorded window size (the features stage always records it).
FALLBACK_WINDOW_SECONDS = 60


def read_points(session: Session, job_id: int) -> list[AnomalyPoint]:
    """The anomalies of a job, reduced to what grouping needs."""
    query = select(
        Anomaly.id, Anomaly.service, Anomaly.window_start, Anomaly.window_end, Anomaly.severity
    ).where(Anomaly.job_id == job_id)
    return [
        AnomalyPoint(anomaly_id, service, start, end, severity)
        for anomaly_id, service, start, end, severity in session.execute(query)
    ]


def build_incidents(
    session: Session, job: AnalysisJob, max_gap_windows: int = MAX_GAP_WINDOWS
) -> int:
    """Group the job's anomalies into incidents and save them. Returns the number of incidents.

    Each incident also gets its error clusters and its evidence (see incident_evidence.py).
    Incidents saved earlier for this job are replaced.
    """
    window_seconds = (job.parameters or {}).get("window_seconds", FALLBACK_WINDOW_SECONDS)
    max_gap = timedelta(seconds=window_seconds * max_gap_windows)
    groups = group_anomalies(read_points(session, job.id), max_gap)
    cluster_infos = read_cluster_infos(session, job.id)

    # Deleting an incident also deletes its links (ON DELETE CASCADE).
    session.execute(delete(Incident).where(Incident.job_id == job.id))
    for group in groups:
        services = services_in_order(group)
        start = min(point.start for point in group)
        end = max(point.end for point in group)
        incident = Incident(
            job_id=job.id,
            title=make_title(services, start, end),
            severity=highest_severity(group),
            start_time=start,
            end_time=end,
            affected_services=services,
        )
        session.add(incident)
        session.flush()  # gives the incident its id
        links = [{"incident_id": incident.id, "anomaly_id": point.id} for point in group]
        session.execute(insert(IncidentAnomaly), links)
        attach_evidence(session, job, incident, group, window_seconds, cluster_infos)
    session.commit()
    return len(groups)
