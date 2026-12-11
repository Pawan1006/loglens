"""Time windows computed on the real sample logs, checked against numbers we have looked at.

The sample files are generated with fixed content, so these numbers do not change unless
the parser or the window code changes.
"""

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.metric_window import MetricWindow
from app.db.models.upload import Upload
from app.services.features import save_windows
from app.services.ingest import ingest_upload
from app.services.jobs import create_job

SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"
INCIDENT_START = datetime(2026, 3, 1, 10, 5, tzinfo=UTC)
INCIDENT_END = datetime(2026, 3, 1, 10, 7, tzinfo=UTC)


def windows_of_sample(session: Session, filename: str) -> list[MetricWindow]:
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
    return list(session.scalars(select(MetricWindow).where(MetricWindow.job_id == job.id)))


def total(
    rows: list[MetricWindow],
    field: str,
    service: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> int:
    """Sum one counter over the windows of a service and a time range (end is excluded)."""
    return sum(
        getattr(row, field)
        for row in rows
        if (service is None or row.service == service)
        and (start is None or row.window_start >= start)
        and (end is None or row.window_start < end)
    )


def peak(rows: list[MetricWindow], service: str) -> tuple[datetime, int]:
    """The first window with the most errors for a service, and its error count."""
    mine = [row for row in rows if row.service == service]
    most = max(row.error_count for row in mine)
    return min(row.window_start for row in mine if row.error_count == most), most


@pytest.mark.parametrize(
    ("filename", "entries", "window_count", "errors", "warnings"),
    [
        ("bad_deploy.jsonl", 2655, 50, 41, 9),
        ("db_timeout.jsonl", 2806, 50, 250, 157),
        ("normal_baseline.jsonl", 2676, 25, 4, 8),
        ("storage_outage.log", 2084, 50, 113, 146),
    ],
)
def test_the_windows_account_for_every_entry(
    db_session: Session,
    filename: str,
    entries: int,
    window_count: int,
    errors: int,
    warnings: int,
) -> None:
    rows = windows_of_sample(db_session, filename)

    assert len(rows) == window_count
    assert total(rows, "entry_count") == entries
    assert total(rows, "error_count") == errors
    assert total(rows, "warning_count") == warnings


@pytest.mark.parametrize(
    ("filename", "service", "errors_during", "peak_minute", "peak_errors"),
    [
        ("bad_deploy.jsonl", "orders-api", 18, 6, 10),
        ("db_timeout.jsonl", "postgres-proxy", 79, 6, 44),
        ("storage_outage.log", "storage.Client", 34, 5, 19),
    ],
)
def test_the_root_cause_service_is_quiet_before_and_loud_during_the_incident(
    db_session: Session,
    filename: str,
    service: str,
    errors_during: int,
    peak_minute: int,
    peak_errors: int,
) -> None:
    rows = windows_of_sample(db_session, filename)

    assert total(rows, "error_count", service, end=INCIDENT_START) == 0
    assert total(rows, "error_count", service, INCIDENT_START, INCIDENT_END) == errors_during
    assert peak(rows, service) == (datetime(2026, 3, 1, 10, peak_minute, tzinfo=UTC), peak_errors)


@pytest.mark.parametrize(
    ("filename", "service", "warnings_before", "warnings_during"),
    [
        ("db_timeout.jsonl", "postgres-proxy", 1, 116),
        ("storage_outage.log", "storage.Client", 0, 131),
    ],
)
def test_warnings_jump_during_the_incident(
    db_session: Session,
    filename: str,
    service: str,
    warnings_before: int,
    warnings_during: int,
) -> None:
    rows = windows_of_sample(db_session, filename)

    assert total(rows, "warning_count", service, end=INCIDENT_START) == warnings_before
    assert total(rows, "warning_count", service, INCIDENT_START, INCIDENT_END) == warnings_during


def test_a_service_that_goes_quiet_shows_a_drop(db_session: Session) -> None:
    """In db_timeout, payments logs far less during the incident (4 vs 17 entries a window)."""
    rows = windows_of_sample(db_session, "db_timeout.jsonl")

    def average(start: datetime | None, end: datetime | None) -> float:
        selected = [
            row
            for row in rows
            if row.service == "payments"
            and (start is None or row.window_start >= start)
            and (end is None or row.window_start < end)
        ]
        return sum(row.entry_count for row in selected) / len(selected)

    assert average(INCIDENT_START, INCIDENT_END) < average(None, INCIDENT_START) / 2


def test_the_normal_baseline_has_only_small_error_bursts(db_session: Session) -> None:
    """The quiet log is not error-free: one window has 2 errors. A detector must allow that."""
    rows = windows_of_sample(db_session, "normal_baseline.jsonl")

    assert max(row.error_count for row in rows) == 2
    assert sum(1 for row in rows if row.error_count > 0) <= 4
