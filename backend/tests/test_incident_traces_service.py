"""Tests for the trace evidence stored with incidents."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly
from app.db.models.incident import Incident
from app.db.models.log_entry import LogEntry
from app.db.models.upload import Upload
from app.services import incident_evidence, incidents, jobs

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)

# (second after 10:00:00, service, level, trace id, message)
ENTRIES = [
    (309, "api", "INFO", "t1", "Started"),  # INFO: not a problem entry
    (310, "db", "ERROR", "t1", "Query failed"),
    (311, "api", "ERROR", "t1", "Upstream failed"),
    (312, "gateway", "ERROR", "t1", "Request failed"),
    (320, "db", "ERROR", "t2", "Query failed"),
    (321, "api", "ERROR", "t2", "Upstream failed"),
    (322, "gateway", "ERROR", "t2", "Request failed"),
    (330, "db", "ERROR", None, "Query failed"),  # no trace id: ignored here
    (370, "api", "ERROR", "t3", "Upstream failed"),
    (371, "gateway", "ERROR", "t3", "Request failed"),
    (1800, "api", "ERROR", "t9", "Upstream failed"),  # far outside the incident
]


def build_job(session: Session, entries: list) -> AnalysisJob:
    """A job with these entries and two anomalies (db at 10:05, api at 10:06)."""
    upload = Upload(filename="t.log", stored_path="uploads/t.upload", size_bytes=1, sha256="0" * 64)
    session.add(upload)
    session.commit()
    for second, service, level, trace_id, message in entries:
        session.add(
            LogEntry(
                upload_id=upload.id,
                line_number=1,
                timestamp=START + timedelta(seconds=second),
                level=level,
                service=service,
                trace_id=trace_id,
                message=message,
            )
        )
    session.commit()

    job = jobs.create_job(session, upload.id)
    job.parameters = {"window_seconds": 60}
    session.commit()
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


def traces_of(session: Session, job: AnalysisJob) -> dict:
    incident = session.scalars(select(Incident).where(Incident.job_id == job.id)).one()
    return incident.evidence["traces"]


def test_the_incident_shows_where_failures_started_in_each_request(db_session: Session) -> None:
    job = build_job(db_session, ENTRIES)

    incidents.build_incidents(db_session, job)

    traces = traces_of(db_session, job)
    assert traces["traces_with_problems"] == 3  # t1, t2 and t3 (t9 is outside the window)
    assert traces["traces_across_services"] == 3
    assert traces["first_service"] == [
        {"service": "db", "traces": 2},
        {"service": "api", "traces": 1},
    ]
    assert traces["hops"] == [
        {"from": "api", "to": "gateway", "traces": 3},
        {"from": "db", "to": "api", "traces": 2},
    ]
    assert traces["truncated"] is False


def test_a_log_without_trace_ids_has_an_empty_trace_summary(db_session: Session) -> None:
    job = build_job(db_session, [(310, "db", "ERROR", None, "Query failed")])

    incidents.build_incidents(db_session, job)

    assert traces_of(db_session, job) == {
        "traces_with_problems": 0,
        "traces_across_services": 0,
        "first_service": [],
        "hops": [],
        "truncated": False,
    }


def test_too_many_trace_entries_are_cut_and_reported(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = build_job(db_session, ENTRIES)
    monkeypatch.setattr(incident_evidence, "MAX_TRACE_ENTRIES", 2)

    incidents.build_incidents(db_session, job)

    traces = traces_of(db_session, job)
    assert traces["truncated"] is True
    assert traces["traces_with_problems"] == 1  # only the two earliest entries, both of t1
