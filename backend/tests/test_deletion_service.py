"""Tests for deleting an upload and everything made from it."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import (
    Anomaly,
    ClusterTemplate,
    ErrorCluster,
    Hypothesis,
    Incident,
    IncidentAnomaly,
    IncidentCluster,
    LlmExplanation,
    LogEntry,
    LogTemplate,
    MetricWindow,
    ParseError,
    Report,
    Upload,
)
from app.services.deletion import UploadBusyError, UploadNotFoundError, delete_upload
from app.services.jobs import claim_next_job, complete_job, create_job

NOW = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)


def row_counts(session: Session) -> dict[str, int]:
    """The number of rows in EVERY table. The tables come from the models, so a table added
    in the future is checked automatically."""
    return {
        table.name: session.scalar(select(func.count()).select_from(table)) or 0
        for table in Base.metadata.sorted_tables
    }


def write_file(data_dir: Path, relative_path: str) -> Path:
    path = data_dir / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("secret log text")
    return path


def build_results(session: Session, data_dir: Path, name: str) -> Upload:
    """An upload with a row in every table that depends on it, and two files on disk."""
    write_file(data_dir, f"uploads/{name}.upload")
    write_file(data_dir, f"reports/{name}.html")

    upload = Upload(
        filename=f"{name}.log",
        stored_path=f"uploads/{name}.upload",
        size_bytes=15,
        sha256=name.ljust(64, "0"),
    )
    session.add(upload)
    session.commit()

    job = create_job(session, upload.id)
    end = NOW + timedelta(minutes=1)

    template = LogTemplate(
        upload_id=upload.id, template_hash=name, template_text="Timeout <NUM>", occurrences=1
    )
    cluster = ErrorCluster(
        job_id=job.id,
        algorithm="agglomerative",
        representative_text="Timeout",
        size=1,
        first_seen=NOW,
        last_seen=end,
    )
    anomaly = Anomaly(
        job_id=job.id,
        service="api",
        metric="error_count",
        window_start=NOW,
        window_end=end,
        observed_value=8,
        baseline_value=0,
        score=5.0,
        detector="robust_zscore",
        severity="high",
    )
    incident = Incident(
        job_id=job.id,
        title="Anomalies in api",
        severity="high",
        start_time=NOW,
        end_time=end,
        affected_services=["api"],
    )
    session.add_all([template, cluster, anomaly, incident])
    session.flush()  # gives every new row its id

    session.add_all(
        [
            LogEntry(
                upload_id=upload.id,
                line_number=1,
                timestamp=NOW,
                level="ERROR",
                service="api",
                message="Timeout 5",
                template_id=template.id,
            ),
            ParseError(
                upload_id=upload.id, line_number=2, reason="no timestamp found", raw_sample="bad"
            ),
            MetricWindow(
                job_id=job.id,
                service="api",
                window_start=NOW,
                window_seconds=60,
                entry_count=1,
                error_count=1,
                warning_count=0,
            ),
            ClusterTemplate(cluster_id=cluster.id, template_id=template.id),
            IncidentAnomaly(incident_id=incident.id, anomaly_id=anomaly.id),
            IncidentCluster(incident_id=incident.id, cluster_id=cluster.id),
            Hypothesis(
                incident_id=incident.id,
                rank=1,
                root_cause_service="api",
                description="api may be the origin.",
                score=0.9,
                confidence="high",
            ),
            LlmExplanation(
                incident_id=incident.id,
                model="llama3.2:3b",
                prompt_hash="0" * 64,
                status="ok",
                grounded=True,
                explanation="A paragraph.",
            ),
            Report(job_id=job.id, format="html", file_path=f"reports/{name}.html"),
        ]
    )
    session.commit()
    complete_job(session, job.id)  # a finished job does not block deleting
    return upload


def test_the_helper_fills_every_table(db_session: Session, tmp_path: Path) -> None:
    """Without this, 'everything was deleted' could be true only because nothing was there."""
    build_results(db_session, tmp_path, "a")

    # A visitor is not part of an upload's results: deleting an upload must keep the visitor.
    skipped = {"visitors"}
    empty = [
        name for name, count in row_counts(db_session).items() if count == 0 and name not in skipped
    ]
    assert empty == [], f"build_results() does not fill these tables: {empty}"


def test_delete_removes_every_row_and_every_file(db_session: Session, tmp_path: Path) -> None:
    upload = build_results(db_session, tmp_path, "a")

    delete_upload(db_session, upload.id, tmp_path)

    assert set(row_counts(db_session).values()) == {0}
    assert not (tmp_path / "uploads/a.upload").exists()
    assert not (tmp_path / "reports/a.html").exists()


def test_delete_leaves_other_uploads_untouched(db_session: Session, tmp_path: Path) -> None:
    build_results(db_session, tmp_path, "b")
    counts_with_only_b = row_counts(db_session)
    first = build_results(db_session, tmp_path, "a")

    delete_upload(db_session, first.id, tmp_path)

    assert row_counts(db_session) == counts_with_only_b
    assert (tmp_path / "uploads/b.upload").exists()
    assert (tmp_path / "reports/b.html").exists()


def test_unknown_upload_raises(db_session: Session, tmp_path: Path) -> None:
    with pytest.raises(UploadNotFoundError):
        delete_upload(db_session, 999, tmp_path)


def test_refuses_while_a_job_is_queued_or_running(db_session: Session, tmp_path: Path) -> None:
    write_file(tmp_path, "uploads/x.upload")
    upload = Upload(filename="x.log", stored_path="uploads/x.upload", size_bytes=1, sha256="x" * 64)
    db_session.add(upload)
    db_session.commit()

    create_job(db_session, upload.id)  # queued
    with pytest.raises(UploadBusyError):
        delete_upload(db_session, upload.id, tmp_path)

    claim_next_job(db_session)  # now running
    with pytest.raises(UploadBusyError):
        delete_upload(db_session, upload.id, tmp_path)

    # Nothing was deleted by the refused attempts.
    assert db_session.get(Upload, upload.id) is not None
    assert (tmp_path / "uploads/x.upload").exists()


def test_a_file_that_is_already_gone_does_not_stop_the_delete(
    db_session: Session, tmp_path: Path
) -> None:
    upload = build_results(db_session, tmp_path, "a")
    (tmp_path / "uploads/a.upload").unlink()

    delete_upload(db_session, upload.id, tmp_path)

    assert set(row_counts(db_session).values()) == {0}


def test_a_path_outside_the_data_folder_is_never_followed(
    db_session: Session, tmp_path: Path
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("not ours")
    upload = Upload(filename="x.log", stored_path="../outside.txt", size_bytes=1, sha256="x" * 64)
    db_session.add(upload)
    db_session.commit()

    delete_upload(db_session, upload.id, data_dir)

    assert db_session.get(Upload, upload.id) is None  # the record is gone ...
    assert outside.exists()  # ... but a file outside the data folder was not touched
