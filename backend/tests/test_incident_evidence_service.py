"""Tests for storing the clusters and the evidence of incidents."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly
from app.db.models.incident import Incident
from app.db.models.incident_cluster import IncidentCluster
from app.db.models.log_entry import LogEntry
from app.db.models.upload import Upload
from app.services import clusters, incidents, jobs, templates

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
TIMEOUT = "Connection timeout after <NUM> ms"
GATEWAY = "Payment gateway unreachable, giving up"

# (second after 10:00:00, service, level, message)
ENTRIES = [
    (5, "api", "INFO", "Started"),
    (310, "db", "ERROR", "Connection timeout after 5 ms"),
    (320, "db", "ERROR", "Connection timeout after 7 ms"),
    (330, "db", "ERROR", "Connection timeout after 9 ms"),
    (370, "api", "ERROR", "Payment gateway unreachable, giving up"),
    (380, "api", "ERROR", "Payment gateway unreachable, giving up"),
    (390, "payments", "WARNING", "Card declined for order 7"),  # inside the incident
    (1200, "payments", "WARNING", "Card declined for order 8"),  # the rest is far away:
    (1260, "payments", "WARNING", "Card declined for order 9"),  # background noise
    (1320, "payments", "WARNING", "Card declined for order 10"),
]


def build_job(session: Session) -> AnalysisJob:
    """A job with entries, templates, clusters and two anomalies (db at 10:05, api at 10:06)."""
    upload = Upload(filename="t.log", stored_path="uploads/t.upload", size_bytes=1, sha256="0" * 64)
    session.add(upload)
    session.commit()
    for second, service, level, message in ENTRIES:
        session.add(
            LogEntry(
                upload_id=upload.id,
                line_number=1,
                timestamp=START + timedelta(seconds=second),
                level=level,
                service=service,
                message=message,
            )
        )
    session.commit()

    job = jobs.create_job(session, upload.id)
    job.parameters = {"window_seconds": 60}
    session.commit()
    templates.assign_templates(session, upload.id)
    clusters.save_clusters(session, job)
    for service, minute in (("db", 5), ("api", 6)):
        start = START + timedelta(minutes=minute)
        session.add(
            Anomaly(
                job_id=job.id,
                service=service,
                metric="error_count",
                window_start=start,
                window_end=start + timedelta(minutes=1),
                observed_value=10.0,
                baseline_value=1.0,
                score=5.0,
                detector="robust_zscore",
                severity="high",
            )
        )
    session.commit()
    return job


def only_incident(session: Session, job: AnalysisJob) -> Incident:
    return session.scalars(select(Incident).where(Incident.job_id == job.id)).one()


def test_an_incident_gets_its_clusters_and_timing_evidence(db_session: Session) -> None:
    job = build_job(db_session)

    assert incidents.build_incidents(db_session, job) == 1

    incident = only_incident(db_session, job)
    evidence = incident.evidence
    assert evidence["window"] == {
        "start": "2026-03-01T10:04:00.000Z",  # incident start 10:05 minus one window
        "end": "2026-03-01T10:08:00.000Z",  # incident end 10:07 plus one window
    }

    services = evidence["services"]
    assert [row["service"] for row in services] == ["db", "api", "payments"]
    db, api, payments = services
    assert db["first_anomaly"] == "2026-03-01T10:05:00.000Z"
    assert db["first_problem"] == "2026-03-01T10:05:10.000Z"
    assert db["problem_entries"] == 3
    assert api["first_problem"] == "2026-03-01T10:06:10.000Z"
    assert api["problem_entries"] == 2
    assert payments["first_anomaly"] is None  # no anomaly, but one warning inside the window
    assert payments["first_problem"] == "2026-03-01T10:06:30.000Z"
    assert payments["problem_entries"] == 1  # the three later warnings are outside

    # The two failure clusters belong; "Card declined" (1 of 4 entries inside) does not.
    by_text = {cluster["text"]: cluster for cluster in evidence["clusters"]}
    assert set(by_text) == {TIMEOUT, GATEWAY}
    timeout = by_text[TIMEOUT]
    assert timeout["entries_in_window"] == 3
    assert timeout["share"] == 1.0
    assert timeout["first_seen"] == "2026-03-01T10:05:10.000Z"
    assert timeout["services"] == [
        {"service": "db", "entries": 3, "first_seen": "2026-03-01T10:05:10.000Z"}
    ]

    linked = db_session.scalars(
        select(IncidentCluster.cluster_id).where(IncidentCluster.incident_id == incident.id)
    ).all()
    assert set(linked) == {cluster["cluster_id"] for cluster in evidence["clusters"]}


def test_running_again_does_not_duplicate_the_cluster_links(db_session: Session) -> None:
    job = build_job(db_session)
    incidents.build_incidents(db_session, job)

    incidents.build_incidents(db_session, job)

    links = db_session.scalars(select(IncidentCluster)).all()
    assert len(links) == 2
    assert len(only_incident(db_session, job).evidence["clusters"]) == 2
