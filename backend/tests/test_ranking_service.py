"""Tests for storing hypotheses, and for the ranking stage of the worker."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models.analysis_job import AnalysisJob
from app.db.models.hypothesis import Hypothesis
from app.db.models.incident import Incident
from app.db.models.upload import Upload
from app.ranking.scoring import SIGNAL_WEIGHTS
from app.services import jobs, ranking, worker

START = datetime(2026, 3, 1, 10, 5, tzinfo=UTC)


def cluster(service: str, first_seen: str) -> dict[str, Any]:
    item = {"service": service, "entries": 5, "first_seen": f"2026-03-01T{first_seen}.000Z"}
    return {"services": [item]}


EVIDENCE = {
    "services": [
        {"service": "api-gateway", "anomalies": 2},
        {"service": "orders-api", "anomalies": 2},
        {"service": "postgres-proxy", "anomalies": 3},
        {"service": "payments", "anomalies": 0},
    ],
    "clusters": [
        cluster("api-gateway", "10:04:50"),
        cluster("orders-api", "10:05:06"),
        cluster("postgres-proxy", "10:05:00"),
        cluster("payments", "10:04:50"),
    ],
    "traces": {
        "traces_with_problems": 10,
        "traces_across_services": 8,
        "first_service": [
            {"service": "postgres-proxy", "traces": 8},
            {"service": "payments", "traces": 2},
        ],
        "hops": [],
        "truncated": False,
    },
}


def make_incident(session: Session, evidence: dict | None) -> tuple[AnalysisJob, Incident]:
    upload = Upload(filename="t.log", stored_path="uploads/t.upload", size_bytes=1, sha256="0" * 64)
    session.add(upload)
    session.commit()
    job = jobs.create_job(session, upload.id)
    incident = Incident(
        job_id=job.id,
        title="Anomalies in postgres-proxy",
        severity="high",
        start_time=START,
        end_time=START + timedelta(minutes=2),
        affected_services=["postgres-proxy"],
        evidence=evidence,
    )
    session.add(incident)
    session.commit()
    return job, incident


def hypotheses_of(session: Session, incident: Incident) -> list[Hypothesis]:
    query = select(Hypothesis).where(Hypothesis.incident_id == incident.id)
    return list(session.scalars(query.order_by(Hypothesis.rank)))


def test_the_ranked_hypotheses_are_stored(db_session: Session) -> None:
    job, incident = make_incident(db_session, EVIDENCE)

    count = ranking.rank_incidents(db_session, job)

    assert count == 4
    rows = hypotheses_of(db_session, incident)
    ranked = [(row.rank, row.root_cause_service) for row in rows]
    assert ranked == [
        (1, "postgres-proxy"),
        (2, "orders-api"),
        (3, "api-gateway"),
        (4, "payments"),
    ]
    best = rows[0]
    assert best.score == pytest.approx(0.9)
    assert best.confidence == "high"
    assert {row.confidence for row in rows[1:]} == {"low"}
    assert best.description.startswith("postgres-proxy is the most likely origin")
    assert [item["signal"] for item in best.evidence] == [
        "trace_first",
        "earliest_onset",
        "detector_flagged",
    ]
    assert best.evidence[0]["contribution"] == pytest.approx(0.4)


def test_running_again_replaces_the_hypotheses(db_session: Session) -> None:
    job, incident = make_incident(db_session, EVIDENCE)
    ranking.rank_incidents(db_session, job)

    ranking.rank_incidents(db_session, job)

    assert len(hypotheses_of(db_session, incident)) == 4


def test_only_the_best_hypotheses_are_stored(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    job, incident = make_incident(db_session, EVIDENCE)
    monkeypatch.setattr(ranking, "MAX_HYPOTHESES", 2)

    assert ranking.rank_incidents(db_session, job) == 2
    assert [row.root_cause_service for row in hypotheses_of(db_session, incident)] == [
        "postgres-proxy",
        "orders-api",
    ]


def test_an_incident_without_evidence_has_no_hypotheses(db_session: Session) -> None:
    job, incident = make_incident(db_session, None)

    assert ranking.rank_incidents(db_session, job) == 0
    assert hypotheses_of(db_session, incident) == []


def test_the_ranking_stage_records_its_settings(db_session: Session, tmp_path: Path) -> None:
    job, incident = make_incident(db_session, EVIDENCE)

    worker.ranking_stage(db_session, job, tmp_path)

    assert job.parameters["ranking_weights"] == SIGNAL_WEIGHTS
    assert job.parameters["ranking_onset_scale_seconds"] == 10.0
    assert len(hypotheses_of(db_session, incident)) == 4
