"""Detector results on the real sample logs: the memory leak and the Isolation Forest.

The exact numbers of forest false alarms are NOT tested here: they can change with the
scikit-learn version. They are recorded in docs/milestones/M7b-isolation-forest.md.
"""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.anomaly.isolation_forest import detect_window_anomalies
from app.anomaly.robust_zscore import detect_anomalies
from app.db.models.upload import Upload
from app.features.windows import WindowStats
from app.services.anomalies import read_windows
from app.services.features import save_windows
from app.services.ingest import ingest_upload
from app.services.jobs import create_job

SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"


def windows_of_sample(session: Session, filename: str) -> list[WindowStats]:
    """Ingest one sample file and return its one-minute windows."""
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
    return read_windows(session, job.id)


def test_the_baseline_follows_the_memory_leak_through_its_warnings(db_session: Session) -> None:
    """The warnings of orders-api are normally 0, so even a slow ramp stands out."""
    anomalies = detect_anomalies(windows_of_sample(db_session, "memory_leak.jsonl"))

    assert [(a.service, a.metric, a.window_start.minute, a.value) for a in anomalies] == [
        ("orders-api", "warning_count", 4, 7),
        ("orders-api", "warning_count", 5, 14),
        ("orders-api", "warning_count", 6, 18),
        ("orders-api", "warning_count", 7, 16),
    ]
    assert all(a.baseline == 0 and a.direction == "up" for a in anomalies)


@pytest.mark.parametrize(
    ("filename", "root_cause", "start_minute", "end_minute"),
    [
        ("bad_deploy.jsonl", "orders-api", 5, 7),
        ("db_timeout.jsonl", "postgres-proxy", 5, 7),
        ("memory_leak.jsonl", "orders-api", 3, 8),
        ("storage_outage.log", "storage.Client", 5, 7),
    ],
)
def test_the_forest_flags_the_root_cause_service_inside_the_incident(
    db_session: Session, filename: str, root_cause: str, start_minute: int, end_minute: int
) -> None:
    start = datetime(2026, 3, 1, 10, start_minute, tzinfo=UTC)
    end = datetime(2026, 3, 1, 10, end_minute, tzinfo=UTC)

    results = detect_window_anomalies(windows_of_sample(db_session, filename))

    assert any(a.service == root_cause and start <= a.window_start < end for a in results)
