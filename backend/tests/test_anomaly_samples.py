"""Anomaly detection on the real sample logs, checked against numbers we have looked at."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.anomaly import Anomaly
from app.db.models.upload import Upload
from app.services.anomalies import save_anomalies
from app.services.features import save_windows
from app.services.ingest import ingest_upload
from app.services.jobs import create_job

SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"
INCIDENT_WINDOWS = {
    datetime(2026, 3, 1, 10, 5, tzinfo=UTC),
    datetime(2026, 3, 1, 10, 6, tzinfo=UTC),
}


def anomalies_of_sample(session: Session, filename: str) -> list[Anomaly]:
    """Run ingest, windows and the detector on one sample file, and return the anomalies."""
    path = SAMPLES / filename
    upload = Upload(
        filename=filename,
        stored_path=filename,
        size_bytes=path.stat().st_size,
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
    )
    session.add(upload)
    session.commit()

    ingest_upload(session, upload.id, path)
    job = create_job(session, upload.id, {"window_seconds": 60})
    save_windows(session, job, 60)
    save_anomalies(session, job)
    return list(session.scalars(select(Anomaly).where(Anomaly.job_id == job.id)))


@pytest.mark.parametrize(
    ("filename", "count", "flagged"),
    [
        (
            "bad_deploy.jsonl",
            4,
            {("api-gateway", "error_count"), ("orders-api", "error_count")},
        ),
        (
            "db_timeout.jsonl",
            15,
            {
                ("api-gateway", "error_count"),
                ("api-gateway", "warning_count"),
                ("inventory", "entry_count"),
                ("inventory", "error_count"),
                ("orders-api", "error_count"),
                ("postgres-proxy", "entry_count"),
                ("postgres-proxy", "error_count"),
                ("postgres-proxy", "warning_count"),
            },
        ),
        ("normal_baseline.jsonl", 0, set()),
        (
            "storage_outage.log",
            10,
            {
                ("ingest.Writer", "error_count"),
                ("scheduler.Scheduler", "error_count"),
                ("storage.Client", "entry_count"),
                ("storage.Client", "error_count"),
                ("storage.Client", "warning_count"),
            },
        ),
    ],
)
def test_the_detector_finds_what_we_saw_in_the_report(
    db_session: Session, filename: str, count: int, flagged: set[tuple[str, str]]
) -> None:
    rows = anomalies_of_sample(db_session, filename)

    assert len(rows) == count
    assert {(row.service, row.metric) for row in rows} == flagged


@pytest.mark.parametrize("filename", ["bad_deploy.jsonl", "db_timeout.jsonl", "storage_outage.log"])
def test_every_anomaly_is_inside_the_incident(db_session: Session, filename: str) -> None:
    """No false alarms before or after the incident, on these samples."""
    rows = anomalies_of_sample(db_session, filename)

    assert rows
    assert {row.window_start for row in rows} <= INCIDENT_WINDOWS


@pytest.mark.parametrize(
    ("filename", "root_cause"),
    [
        ("bad_deploy.jsonl", "orders-api"),
        ("db_timeout.jsonl", "postgres-proxy"),
        ("storage_outage.log", "storage.Client"),
    ],
)
def test_the_root_cause_service_has_a_high_severity_anomaly(
    db_session: Session, filename: str, root_cause: str
) -> None:
    rows = anomalies_of_sample(db_session, filename)

    assert any(row.service == root_cause and row.severity == "high" for row in rows)


@pytest.mark.parametrize(
    ("filename", "root_cause"),
    [("db_timeout.jsonl", "postgres-proxy"), ("storage_outage.log", "storage.Client")],
)
def test_the_strongest_anomaly_belongs_to_the_root_cause(
    db_session: Session, filename: str, root_cause: str
) -> None:
    """Not true for bad_deploy: there the root cause and api-gateway tie exactly."""
    rows = anomalies_of_sample(db_session, filename)

    assert max(rows, key=lambda row: row.score).service == root_cause


@pytest.mark.xfail(
    strict=True,
    reason="Known miss: the drop of payments (about 17 to 4 entries) stays below threshold 3.5",
)
def test_a_service_that_nearly_stops_logging_is_flagged(db_session: Session) -> None:
    """Documents a weakness of the baseline. If this starts passing, remove the xfail."""
    rows = anomalies_of_sample(db_session, "db_timeout.jsonl")

    assert any(row.service == "payments" and row.metric == "entry_count" for row in rows)
