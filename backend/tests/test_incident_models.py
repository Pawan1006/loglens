"""Tests for incidents, hypotheses, LLM explanations and reports."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    AnalysisJob,
    Anomaly,
    ErrorCluster,
    Hypothesis,
    Incident,
    IncidentAnomaly,
    IncidentCluster,
    LlmExplanation,
    Report,
    Upload,
)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def job(db_session: Session) -> AnalysisJob:
    """A saved upload with one saved job, so other rows have something to point to."""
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


def make_incident(session: Session, job: AnalysisJob) -> Incident:
    """Save and return a minimal incident."""
    incident = Incident(
        job_id=job.id,
        title="Database slowdown",
        start_time=NOW,
        end_time=NOW + timedelta(minutes=5),
    )
    session.add(incident)
    session.commit()
    return incident


def make_anomaly(job: AnalysisJob) -> Anomaly:
    """A minimal anomaly row (not yet saved)."""
    return Anomaly(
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


def make_cluster(job: AnalysisJob) -> ErrorCluster:
    """A minimal error cluster row (not yet saved)."""
    return ErrorCluster(
        job_id=job.id,
        algorithm="agglomerative",
        representative_text="Timeout after <NUM> ms",
        first_seen=NOW,
        last_seen=NOW,
    )


def test_incident_defaults(db_session: Session, job: AnalysisJob) -> None:
    incident = make_incident(db_session, job)
    db_session.refresh(incident)

    assert incident.severity == "medium"
    assert incident.affected_services is None
    assert incident.start_time == NOW  # comes back as UTC


def test_incident_links_to_anomalies_and_clusters(db_session: Session, job: AnalysisJob) -> None:
    incident = make_incident(db_session, job)
    anomaly = make_anomaly(job)
    cluster = make_cluster(job)
    db_session.add_all([anomaly, cluster])
    db_session.commit()

    db_session.add_all(
        [
            IncidentAnomaly(incident_id=incident.id, anomaly_id=anomaly.id),
            IncidentCluster(incident_id=incident.id, cluster_id=cluster.id),
        ]
    )
    db_session.commit()

    assert count_rows(db_session, IncidentAnomaly) == 1
    assert count_rows(db_session, IncidentCluster) == 1


def test_same_anomaly_cannot_be_linked_twice(db_session: Session, job: AnalysisJob) -> None:
    incident = make_incident(db_session, job)
    anomaly = make_anomaly(job)
    db_session.add(anomaly)
    db_session.commit()

    db_session.add(IncidentAnomaly(incident_id=incident.id, anomaly_id=anomaly.id))
    db_session.commit()

    db_session.add(IncidentAnomaly(incident_id=incident.id, anomaly_id=anomaly.id))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_hypothesis_keeps_evidence_and_defaults(db_session: Session, job: AnalysisJob) -> None:
    incident = make_incident(db_session, job)
    evidence = [{"signal": "first_anomaly", "service": "db", "weight": 0.5}]
    hypothesis = Hypothesis(
        incident_id=incident.id,
        rank=1,
        root_cause_service="db",
        description="Database connections ran out",
        score=0.82,
        evidence=evidence,
    )
    db_session.add(hypothesis)
    db_session.commit()
    db_session.refresh(hypothesis)

    assert hypothesis.confidence == "low"  # the default
    assert hypothesis.evidence == evidence
    assert hypothesis.score == 0.82


def test_hypothesis_ranks_are_unique_per_incident(db_session: Session, job: AnalysisJob) -> None:
    first = make_incident(db_session, job)
    second = make_incident(db_session, job)

    def hypothesis_for(incident: Incident) -> Hypothesis:
        return Hypothesis(
            incident_id=incident.id,
            rank=1,
            root_cause_service="db",
            description="guess",
            score=0.5,
        )

    db_session.add(hypothesis_for(first))
    db_session.commit()

    # Rank 1 in a DIFFERENT incident is fine.
    db_session.add(hypothesis_for(second))
    db_session.commit()

    # A second rank 1 in the SAME incident is not.
    db_session.add(hypothesis_for(first))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_llm_explanation_defaults(db_session: Session, job: AnalysisJob) -> None:
    incident = make_incident(db_session, job)
    explanation = LlmExplanation(
        incident_id=incident.id,
        model="llama3.2",
        prompt_hash="b" * 64,
        explanation="The database ran out of connections.",
    )
    db_session.add(explanation)
    db_session.commit()
    db_session.refresh(explanation)

    assert explanation.status == "ok"
    assert explanation.grounded is False  # not trusted until our checks say so
    assert explanation.created_at.tzinfo is not None  # comes back as UTC


def test_deleting_an_anomaly_only_removes_the_link(db_session: Session, job: AnalysisJob) -> None:
    incident = make_incident(db_session, job)
    anomaly = make_anomaly(job)
    db_session.add(anomaly)
    db_session.commit()
    db_session.add(IncidentAnomaly(incident_id=incident.id, anomaly_id=anomaly.id))
    db_session.commit()

    db_session.delete(anomaly)
    db_session.commit()

    assert count_rows(db_session, IncidentAnomaly) == 0
    assert count_rows(db_session, Incident) == 1  # the incident itself stays


def test_deleting_a_job_deletes_everything_below_it(db_session: Session, job: AnalysisJob) -> None:
    incident = make_incident(db_session, job)
    anomaly = make_anomaly(job)
    cluster = make_cluster(job)
    db_session.add_all([anomaly, cluster])
    db_session.commit()
    db_session.add_all(
        [
            IncidentAnomaly(incident_id=incident.id, anomaly_id=anomaly.id),
            IncidentCluster(incident_id=incident.id, cluster_id=cluster.id),
            Hypothesis(
                incident_id=incident.id,
                rank=1,
                root_cause_service="db",
                description="guess",
                score=0.5,
            ),
            LlmExplanation(
                incident_id=incident.id,
                model="llama3.2",
                prompt_hash="b" * 64,
                explanation="text",
            ),
            Report(job_id=job.id, format="html", file_path="data/reports/1.html"),
        ]
    )
    db_session.commit()

    db_session.delete(job)
    db_session.commit()

    for model in (
        Incident,
        IncidentAnomaly,
        IncidentCluster,
        Hypothesis,
        LlmExplanation,
        Report,
        Anomaly,
        ErrorCluster,
    ):
        assert count_rows(db_session, model) == 0, model.__name__
