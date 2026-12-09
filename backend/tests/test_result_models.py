"""Tests for the tables that hold detection results."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    AnalysisJob,
    Anomaly,
    ClusterTemplate,
    ErrorCluster,
    LogTemplate,
    MetricWindow,
    Upload,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def job(db_session: Session) -> AnalysisJob:
    """A saved upload with one saved job, so result rows have something to point to."""
    upload = Upload(
        filename="app.log",
        stored_path="data/uploads/1.log",
        size_bytes=123,
        sha256="a" * 64,
    )
    db_session.add(upload)
    db_session.commit()

    analysis_job = AnalysisJob(upload_id=upload.id)
    db_session.add(analysis_job)
    db_session.commit()
    return analysis_job


def count_rows(session: Session, model: type) -> int:
    """How many rows the table of this model has."""
    return session.scalar(select(func.count()).select_from(model)) or 0


def make_window(job: AnalysisJob, service: str = "db") -> MetricWindow:
    """A minimal window row for the given job."""
    return MetricWindow(job_id=job.id, service=service, window_start=NOW, window_seconds=60)


def test_metric_window_defaults(db_session: Session, job: AnalysisJob) -> None:
    window = make_window(job)
    db_session.add(window)
    db_session.commit()
    db_session.refresh(window)

    assert window.entry_count == 0
    assert window.error_count == 0
    assert window.warning_count == 0
    assert window.new_template_count == 0
    assert window.features is None
    assert window.window_start == NOW  # comes back as UTC


def test_only_one_window_per_service_and_time(db_session: Session, job: AnalysisJob) -> None:
    db_session.add(make_window(job))
    db_session.commit()

    db_session.add(make_window(job))  # same job, service and start time
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_anomaly_keeps_its_numbers(db_session: Session, job: AnalysisJob) -> None:
    anomaly = Anomaly(
        job_id=job.id,
        service="db",
        metric="error_count",
        window_start=NOW,
        window_end=NOW + timedelta(minutes=1),
        observed_value=40.0,
        baseline_value=2.0,
        score=12.5,
        detector="robust_zscore",
    )
    db_session.add(anomaly)
    db_session.commit()
    db_session.refresh(anomaly)

    assert anomaly.observed_value == 40.0
    assert anomaly.baseline_value == 2.0
    assert anomaly.score == 12.5
    assert anomaly.severity == "medium"  # the default


def test_cluster_can_hold_several_templates(db_session: Session, job: AnalysisJob) -> None:
    cluster = ErrorCluster(
        job_id=job.id,
        algorithm="agglomerative",
        representative_text="Timeout after <NUM> ms",
        first_seen=NOW,
        last_seen=NOW,
    )
    first = LogTemplate(upload_id=job.upload_id, template_hash="h1", template_text="t1")
    second = LogTemplate(upload_id=job.upload_id, template_hash="h2", template_text="t2")
    db_session.add_all([cluster, first, second])
    db_session.commit()
    assert cluster.size == 0  # the default

    db_session.add_all(
        [
            ClusterTemplate(cluster_id=cluster.id, template_id=first.id),
            ClusterTemplate(cluster_id=cluster.id, template_id=second.id),
        ]
    )
    db_session.commit()

    assert count_rows(db_session, ClusterTemplate) == 2


def test_template_cannot_join_the_same_cluster_twice(db_session: Session, job: AnalysisJob) -> None:
    cluster = ErrorCluster(
        job_id=job.id,
        algorithm="agglomerative",
        representative_text="t",
        first_seen=NOW,
        last_seen=NOW,
    )
    template = LogTemplate(upload_id=job.upload_id, template_hash="h1", template_text="t")
    db_session.add_all([cluster, template])
    db_session.commit()

    db_session.add(ClusterTemplate(cluster_id=cluster.id, template_id=template.id))
    db_session.commit()

    db_session.add(ClusterTemplate(cluster_id=cluster.id, template_id=template.id))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def add_all_kinds_of_results(db_session: Session, job: AnalysisJob) -> None:
    """Save one row of every result table for the job (used by the delete tests)."""
    cluster = ErrorCluster(
        job_id=job.id,
        algorithm="agglomerative",
        representative_text="t",
        first_seen=NOW,
        last_seen=NOW,
    )
    template = LogTemplate(upload_id=job.upload_id, template_hash="h1", template_text="t")
    db_session.add_all([cluster, template, make_window(job)])
    db_session.add(
        Anomaly(
            job_id=job.id,
            service="db",
            metric="error_count",
            window_start=NOW,
            window_end=NOW + timedelta(minutes=1),
            observed_value=40.0,
            baseline_value=2.0,
            score=12.5,
            detector="robust_zscore",
        )
    )
    db_session.commit()
    db_session.add(ClusterTemplate(cluster_id=cluster.id, template_id=template.id))
    db_session.commit()


def test_deleting_a_job_deletes_its_results_but_not_the_templates(
    db_session: Session, job: AnalysisJob
) -> None:
    add_all_kinds_of_results(db_session, job)

    db_session.delete(job)
    db_session.commit()

    assert count_rows(db_session, MetricWindow) == 0
    assert count_rows(db_session, Anomaly) == 0
    assert count_rows(db_session, ErrorCluster) == 0
    assert count_rows(db_session, ClusterTemplate) == 0
    # Templates belong to the upload, so they stay when only the job is deleted.
    assert count_rows(db_session, LogTemplate) == 1


def test_deleting_an_upload_deletes_everything_below_it(
    db_session: Session, job: AnalysisJob
) -> None:
    add_all_kinds_of_results(db_session, job)
    upload = db_session.get(Upload, job.upload_id)

    db_session.delete(upload)
    db_session.commit()

    # upload -> job -> results: the delete passes down through both levels.
    assert count_rows(db_session, AnalysisJob) == 0
    assert count_rows(db_session, MetricWindow) == 0
    assert count_rows(db_session, Anomaly) == 0
    assert count_rows(db_session, ErrorCluster) == 0
    assert count_rows(db_session, ClusterTemplate) == 0
    assert count_rows(db_session, LogTemplate) == 0
