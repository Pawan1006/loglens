"""Tests for storing anomalies, and for the anomalies stage of the worker."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.anomaly import Anomaly
from app.db.models.metric_window import MetricWindow
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.services import anomalies, jobs, worker

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)


def make_upload(session: Session) -> Upload:
    upload = Upload(filename="t.log", stored_path="uploads/t.upload", size_bytes=1, sha256="0" * 64)
    session.add(upload)
    session.commit()
    return upload


def add_windows(session: Session, job: AnalysisJob, service: str, errors: list[int]) -> None:
    """One-minute windows of a service. Only the error counts vary."""
    session.add_all(
        MetricWindow(
            job_id=job.id,
            service=service,
            window_start=START + timedelta(minutes=index),
            window_seconds=60,
            entry_count=50,
            error_count=value,
            warning_count=0,
            new_template_count=0,
            features={"trace_count": 0},
        )
        for index, value in enumerate(errors)
    )
    session.commit()


def stored(session: Session, job: AnalysisJob) -> list[Anomaly]:
    query = select(Anomaly).where(Anomaly.job_id == job.id)
    return list(session.scalars(query.order_by(Anomaly.window_start, Anomaly.metric)))


@pytest.mark.parametrize(
    ("score", "severity"),
    [(3.5, "low"), (5.0, "medium"), (9.99, "medium"), (10.0, "high"), (-12.0, "high")],
)
def test_severity_grows_with_the_score(score: float, severity: str) -> None:
    assert anomalies.severity_of(score) == severity


def test_an_anomaly_is_stored_with_its_details(db_session: Session) -> None:
    job = jobs.create_job(db_session, make_upload(db_session).id)
    add_windows(db_session, job, "api", [0] * 9 + [18])

    count = anomalies.save_anomalies(db_session, job)

    assert count == 1
    (row,) = stored(db_session, job)
    assert row.service == "api"
    assert row.metric == "error_count"
    assert row.window_start == START + timedelta(minutes=9)
    assert row.window_end == START + timedelta(minutes=10)  # start plus the window size
    assert row.observed_value == 18.0
    assert row.baseline_value == 0.0
    assert row.score == pytest.approx(18.0)
    assert row.detector == "robust_zscore"
    assert row.severity == "high"


def test_saving_twice_replaces_the_anomalies(db_session: Session) -> None:
    job = jobs.create_job(db_session, make_upload(db_session).id)
    add_windows(db_session, job, "api", [0] * 9 + [18])
    anomalies.save_anomalies(db_session, job)

    anomalies.save_anomalies(db_session, job)

    assert len(stored(db_session, job)) == 1


def test_only_the_jobs_own_windows_are_used(db_session: Session) -> None:
    job = jobs.create_job(db_session, make_upload(db_session).id)
    other_job = jobs.create_job(db_session, make_upload(db_session).id)
    add_windows(db_session, job, "api", [0] * 10)
    add_windows(db_session, other_job, "api", [0] * 9 + [18])

    assert anomalies.save_anomalies(db_session, job) == 0
    assert stored(db_session, job) == []


def test_the_worker_stage_stores_anomalies_and_records_the_settings(
    db_session: Session, tmp_path: Path
) -> None:
    """Six quiet minutes of one INFO line, then ten errors in the last minute."""
    lines = [
        {"timestamp": f"2026-03-01T10:0{minute}:10Z", "service": "api", "message": "ok"}
        for minute in range(6)
    ]
    lines += [
        {
            "timestamp": f"2026-03-01T10:05:{20 + second}Z",
            "service": "api",
            "level": "ERROR",
            "message": "boom",
        }
        for second in range(10)
    ]
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    text = "\n".join(json.dumps(line) for line in lines) + "\n"
    (data_dir / "uploads" / "t.upload").write_text(text, encoding="utf-8")
    upload = make_upload(db_session)
    job = jobs.create_job(db_session, upload.id)

    worker.process_next_job(create_session_factory(db_session.get_bind()), data_dir)

    db_session.refresh(job)
    assert job.status == "completed"
    assert job.parameters["detector"] == "robust_zscore"
    assert job.parameters["anomaly_threshold"] == 3.5
    rows = stored(db_session, job)
    assert {row.metric for row in rows} == {"entry_count", "error_count"}
    assert {row.window_start for row in rows} == {datetime(2026, 3, 1, 10, 5, tzinfo=UTC)}
