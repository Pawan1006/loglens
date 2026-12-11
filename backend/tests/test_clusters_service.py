"""Tests for storing error clusters, and for the clusters stage of the worker."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.cluster_template import ClusterTemplate
from app.db.models.error_cluster import ErrorCluster
from app.db.models.log_entry import LogEntry
from app.db.models.upload import Upload
from app.db.session import create_session_factory
from app.services import clusters, jobs, templates, worker

START = datetime(2026, 3, 1, 10, 0, tzinfo=UTC)
KITCHEN = "Failed to load products for category kitchen: database connection timeout"
SHOES = "Failed to load products for category shoes: database connection timeout"
UPLOAD = "Upload failed after 3 attempts: storage endpoint unreachable"
UPLOAD_TEMPLATE = "Upload failed after <NUM> attempts: storage endpoint unreachable"


def make_upload(session: Session) -> Upload:
    upload = Upload(filename="t.log", stored_path="uploads/t.upload", size_bytes=1, sha256="0" * 64)
    session.add(upload)
    session.commit()
    return upload


def add_entry(session: Session, upload: Upload, second: int, message: str, level: str) -> None:
    session.add(
        LogEntry(
            upload_id=upload.id,
            line_number=1,
            timestamp=START + timedelta(seconds=second),
            level=level,
            service="api",
            message=message,
        )
    )
    session.commit()


def build_job(session: Session) -> AnalysisJob:
    """Three kitchen errors, two shoes errors, one upload warning and five INFO lines."""
    upload = make_upload(session)
    for second in (10, 20, 30):
        add_entry(session, upload, second, KITCHEN, "ERROR")
    for second in (40, 50):
        add_entry(session, upload, second, SHOES, "ERROR")
    add_entry(session, upload, 60, UPLOAD, "WARNING")
    for second in range(1, 6):
        add_entry(session, upload, second, "Started", "INFO")
    job = jobs.create_job(session, upload.id)
    templates.assign_templates(session, upload.id)
    return job


def clusters_of(session: Session, job: AnalysisJob) -> list[ErrorCluster]:
    query = select(ErrorCluster).where(ErrorCluster.job_id == job.id)
    return list(session.scalars(query.order_by(ErrorCluster.id)))


def links_of(session: Session, cluster: ErrorCluster) -> list[ClusterTemplate]:
    query = select(ClusterTemplate).where(ClusterTemplate.cluster_id == cluster.id)
    return list(session.scalars(query))


def test_problem_templates_are_grouped_and_stored(db_session: Session) -> None:
    job = build_job(db_session)

    count = clusters.save_clusters(db_session, job)

    assert count == 2
    big, small = clusters_of(db_session, job)
    assert big.algorithm == "agglomerative"
    assert big.representative_text == KITCHEN  # the template with the most problem entries
    assert big.size == 5  # 3 + 2 entries, the INFO lines are not counted
    assert big.first_seen == START + timedelta(seconds=10)
    assert big.last_seen == START + timedelta(seconds=50)
    assert len(links_of(db_session, big)) == 2
    assert small.representative_text == UPLOAD_TEMPLATE
    assert small.size == 1
    assert len(links_of(db_session, small)) == 1


def test_running_again_replaces_the_clusters(db_session: Session) -> None:
    job = build_job(db_session)
    clusters.save_clusters(db_session, job)

    clusters.save_clusters(db_session, job)

    assert len(clusters_of(db_session, job)) == 2


def test_a_log_without_warnings_or_errors_has_no_clusters(db_session: Session) -> None:
    upload = make_upload(db_session)
    add_entry(db_session, upload, 1, "Started", "INFO")
    job = jobs.create_job(db_session, upload.id)
    templates.assign_templates(db_session, upload.id)

    assert clusters.save_clusters(db_session, job) == 0
    assert clusters_of(db_session, job) == []


def test_templates_beyond_the_limit_stay_alone(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = build_job(db_session)
    monkeypatch.setattr(clusters, "MAX_CLUSTERED", 1)

    count = clusters.save_clusters(db_session, job)

    assert count == 3  # kitchen, shoes and upload are no longer compared with each other


def test_the_clusters_stage_runs_in_the_pipeline(db_session: Session, tmp_path: Path) -> None:
    lines = [
        {"timestamp": "2026-03-01T12:00:10Z", "service": "api", "level": "ERROR",
         "message": "Timeout after 5 ms"},
        {"timestamp": "2026-03-01T12:00:20Z", "service": "api", "level": "ERROR",
         "message": "Timeout after 9 ms"},
        {"timestamp": "2026-03-01T12:00:30Z", "service": "api", "level": "INFO",
         "message": "Started"},
    ]  # fmt: skip
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    text = "\n".join(json.dumps(line) for line in lines) + "\n"
    (data_dir / "uploads" / "t.upload").write_text(text, encoding="utf-8")
    upload = make_upload(db_session)
    job = jobs.create_job(db_session, upload.id)

    worker.process_next_job(create_session_factory(db_session.get_bind()), data_dir)

    db_session.refresh(job)
    assert job.status == "completed"
    assert job.parameters["cluster_algorithm"] == "agglomerative"
    (cluster,) = clusters_of(db_session, job)
    assert cluster.representative_text == "Timeout after <NUM> ms"
    assert cluster.size == 2
