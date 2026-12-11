"""Tests for storing incidents, and for the correlation stage of the worker."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly
from app.db.models.incident import Incident
from app.db.models.incident_anomaly import IncidentAnomaly
from app.db.models.upload import Upload
from app.services import incidents, jobs, worker

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)


def at(minute: int) -> datetime:
    return START + timedelta(minutes=minute)


def make_job(session: Session, window_seconds: int | None = 60) -> AnalysisJob:
    upload = Upload(filename="t.log", stored_path="uploads/t.upload", size_bytes=1, sha256="0" * 64)
    session.add(upload)
    session.commit()
    job = jobs.create_job(session, upload.id)
    job.parameters = None if window_seconds is None else {"window_seconds": window_seconds}
    session.commit()
    return job


def add_anomaly(
    session: Session,
    job: AnalysisJob,
    service: str,
    start_minute: int,
    severity: str = "low",
    minutes: int = 1,
) -> None:
    session.add(
        Anomaly(
            job_id=job.id,
            service=service,
            metric="error_count",
            window_start=at(start_minute),
            window_end=at(start_minute + minutes),
            observed_value=10.0,
            baseline_value=1.0,
            score=5.0,
            detector="robust_zscore",
            severity=severity,
        )
    )
    session.commit()


def incidents_of(session: Session, job: AnalysisJob) -> list[Incident]:
    query = select(Incident).where(Incident.job_id == job.id)
    return list(session.scalars(query.order_by(Incident.start_time, Incident.id)))


def links_of(session: Session, incident: Incident) -> list[IncidentAnomaly]:
    query = select(IncidentAnomaly).where(IncidentAnomaly.incident_id == incident.id)
    return list(session.scalars(query))


def test_close_anomalies_form_one_incident_and_far_ones_another(db_session: Session) -> None:
    job = make_job(db_session)
    add_anomaly(db_session, job, "db", 5, "medium")
    add_anomaly(db_session, job, "api", 6, "high")
    add_anomaly(db_session, job, "db", 7)
    add_anomaly(db_session, job, "api", 30)

    count = incidents.build_incidents(db_session, job)

    assert count == 2
    first, second = incidents_of(db_session, job)
    assert first.start_time == at(5)
    assert first.end_time == at(8)
    assert first.affected_services == ["db", "api"]  # in the order they first showed trouble
    assert first.severity == "high"
    assert "db" in first.title
    assert len(links_of(db_session, first)) == 3
    assert second.affected_services == ["api"]
    assert second.severity == "low"
    assert len(links_of(db_session, second)) == 1


@pytest.mark.parametrize(("window_seconds", "expected"), [(60, 2), (300, 1)])
def test_the_allowed_gap_grows_with_the_window_size(
    db_session: Session, window_seconds: int, expected: int
) -> None:
    job = make_job(db_session, window_seconds)
    length = window_seconds // 60  # minutes
    add_anomaly(db_session, job, "api", 0, minutes=length)
    add_anomaly(db_session, job, "api", 15, minutes=length)

    assert incidents.build_incidents(db_session, job) == expected


def test_running_again_replaces_the_incidents(db_session: Session) -> None:
    job = make_job(db_session)
    add_anomaly(db_session, job, "db", 5)
    add_anomaly(db_session, job, "api", 6)
    incidents.build_incidents(db_session, job)

    incidents.build_incidents(db_session, job)

    assert len(incidents_of(db_session, job)) == 1
    assert db_session.scalar(select(func.count()).select_from(IncidentAnomaly)) == 2


def test_a_job_without_anomalies_has_no_incidents(db_session: Session) -> None:
    job = make_job(db_session)

    assert incidents.build_incidents(db_session, job) == 0
    assert incidents_of(db_session, job) == []


def test_a_job_without_a_window_size_uses_one_minute(db_session: Session) -> None:
    job = make_job(db_session, window_seconds=None)
    add_anomaly(db_session, job, "api", 5)
    add_anomaly(db_session, job, "api", 7)

    assert incidents.build_incidents(db_session, job) == 1


def test_the_correlation_stage_records_its_setting(db_session: Session, tmp_path: Path) -> None:
    job = make_job(db_session)
    add_anomaly(db_session, job, "db", 5)

    worker.correlation_stage(db_session, job, tmp_path)

    assert job.parameters["incident_max_gap_windows"] == 3
    assert job.parameters["window_seconds"] == 60  # the earlier setting is kept
    assert len(incidents_of(db_session, job)) == 1
