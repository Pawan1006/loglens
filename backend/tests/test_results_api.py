"""Tests for the results endpoints (a temporary database, no real analysis)."""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.api.deps import get_db
from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models import Anomaly, Hypothesis, Incident, MetricWindow, Upload, Visitor
from app.db.session import create_session_factory
from app.main import create_app
from app.services import jobs
from app.services.visitors import COOKIE_NAME, hash_token

TOKEN = "a-test-session-secret"

SIGNALS = [
    {"signal": "trace_first", "value": 0.88, "weight": 0.5, "contribution": 0.44, "detail": "x"},
    {"signal": "earliest_onset", "value": 1.0, "weight": 0.3, "contribution": 0.3, "detail": ""},
    {"signal": "detector_flagged", "value": 1.0, "weight": 0.2, "contribution": 0.2, "detail": ""},
]
EVIDENCE = {
    "services": [{"service": "orders-api", "anomalies": 4, "problem_entries": 30}],
    "clusters": [],
    "traces": {"traces_with_problems": 34},
}


def at(minute: int) -> datetime:
    """A time on the test day, at 10:<minute> UTC."""
    return datetime(2026, 3, 1, 10, minute, tzinfo=UTC)


class World:
    """A test app with a temporary database holding two jobs."""

    def __init__(self, tmp_path: Any) -> None:
        engine = create_engine(
            f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(engine)
        self.factory = create_session_factory(engine)
        with self.factory() as session:  # the person using the API in these tests
            visitor = Visitor(token_hash=hash_token(TOKEN))
            session.add(visitor)
            session.commit()
            self.visitor_id = visitor.id
        self.job_id, self.incident_id, self.other_job_id = self.fill()

        application = create_app(start_worker=False)

        def override_db() -> Any:
            with self.factory() as session:
                yield session

        application.dependency_overrides[get_db] = override_db
        self.client = TestClient(application)
        self.client.cookies.set(COOKIE_NAME, TOKEN)  # signed in as that visitor

    def new_job(self, session: Any, name: str, sha: str) -> int:
        upload = Upload(
            visitor_id=self.visitor_id,
            filename=name,
            stored_path=f"uploads/{name}",
            size_bytes=1,
            sha256=sha,
        )
        session.add(upload)
        session.commit()
        return jobs.create_job(session, upload.id).id

    def fill(self) -> tuple[int, int, int]:
        with self.factory() as session:
            job_id = self.new_job(session, "a.log", "a" * 64)
            other_job_id = self.new_job(session, "b.log", "b" * 64)

            incident = Incident(
                job_id=job_id,
                title="Test incident",
                severity="medium",
                start_time=at(15),
                end_time=at(17),
                affected_services=["orders-api", "api-gateway"],
                evidence=EVIDENCE,
            )
            other = Incident(
                job_id=other_job_id,
                title="Other incident",
                severity="low",
                start_time=at(30),
                end_time=at(31),
                affected_services=["payments"],
                evidence={},
            )
            session.add_all([incident, other])
            session.commit()
            incident_id = incident.id

            session.add_all(
                [
                    Hypothesis(
                        incident_id=incident_id,
                        rank=2,
                        root_cause_service="api-gateway",
                        description="second guess",
                        score=0.5,
                        confidence="low",
                        evidence=[],
                    ),
                    Hypothesis(
                        incident_id=incident_id,
                        rank=1,
                        root_cause_service="orders-api",
                        description="first guess",
                        score=0.94,
                        confidence="high",
                        evidence=SIGNALS,
                    ),
                ]
            )

            # (service, minute, entries, errors, warnings), two services in three windows.
            rows = [
                ("orders-api", 15, 10, 1, 0),
                ("api-gateway", 15, 20, 2, 1),
                ("orders-api", 16, 10, 5, 0),
                ("api-gateway", 16, 20, 6, 2),
                ("orders-api", 17, 10, 0, 0),
                ("api-gateway", 17, 20, 0, 0),
            ]
            for service, minute, entries, errors, warnings in rows:
                session.add(
                    MetricWindow(
                        job_id=job_id,
                        service=service,
                        window_start=at(minute),
                        window_seconds=60,
                        entry_count=entries,
                        error_count=errors,
                        warning_count=warnings,
                    )
                )

            # Added in the "wrong" order on purpose: the API must sort them.
            for service, observed, baseline, score, severity in [
                ("orders-api", 5.0, 0.5, 9.0, "high"),
                ("api-gateway", 6.0, 1.0, 7.5, "medium"),
            ]:
                session.add(
                    Anomaly(
                        job_id=job_id,
                        service=service,
                        metric="error_count",
                        window_start=at(16),
                        window_end=at(17),
                        observed_value=observed,
                        baseline_value=baseline,
                        score=score,
                        detector="robust_zscore",
                        severity=severity,
                    )
                )
            session.commit()
        return job_id, incident_id, other_job_id


@pytest.fixture
def world(tmp_path: Any) -> World:
    return World(tmp_path)


# ---- incident list ----


def test_the_incidents_of_an_unknown_job_give_a_404(world: World) -> None:
    response = world.client.get("/api/v1/jobs/99999/incidents")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_the_incident_list_shows_the_top_hypothesis(world: World) -> None:
    response = world.client.get(f"/api/v1/jobs/{world.job_id}/incidents")

    [item] = response.json()
    assert response.status_code == 200
    assert item["id"] == world.incident_id
    assert item["title"] == "Test incident"
    assert item["severity"] == "medium"
    assert item["start_time"].startswith("2026-03-01T10:15:00")
    assert item["affected_services"] == ["orders-api", "api-gateway"]
    assert item["top_hypothesis"] == {"service": "orders-api", "confidence": "high", "score": 0.94}


def test_incidents_of_different_jobs_are_not_mixed(world: World) -> None:
    mine = world.client.get(f"/api/v1/jobs/{world.job_id}/incidents").json()
    other = world.client.get(f"/api/v1/jobs/{world.other_job_id}/incidents").json()

    assert [item["title"] for item in mine] == ["Test incident"]
    assert [item["title"] for item in other] == ["Other incident"]
    assert other[0]["top_hypothesis"] is None  # this incident has no hypotheses


# ---- incident detail ----


def test_an_unknown_incident_gives_a_404(world: World) -> None:
    response = world.client.get("/api/v1/incidents/99999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INCIDENT_NOT_FOUND"


def test_the_detail_has_ranked_hypotheses_with_their_signals(world: World) -> None:
    body = world.client.get(f"/api/v1/incidents/{world.incident_id}").json()

    assert [item["rank"] for item in body["hypotheses"]] == [1, 2]
    first = body["hypotheses"][0]
    assert first["service"] == "orders-api"
    assert first["description"] == "first guess"
    assert first["confidence"] == "high"
    assert [signal["signal"] for signal in first["signals"]] == [
        "trace_first",
        "earliest_onset",
        "detector_flagged",
    ]
    assert first["signals"][0]["detail"] == "x"
    assert body["hypotheses"][1]["signals"] == []
    assert "root_cause_service" not in first  # the public name is 'service'


def test_the_detail_includes_the_stored_evidence(world: World) -> None:
    body = world.client.get(f"/api/v1/incidents/{world.incident_id}").json()

    assert body["job_id"] == world.job_id
    assert body["evidence"] == EVIDENCE


# ---- timeline ----


def test_the_timeline_adds_the_services_together_per_window(world: World) -> None:
    body = world.client.get(f"/api/v1/jobs/{world.job_id}/timeline").json()

    assert body["window_seconds"] == 60
    counts = [(p["entry_count"], p["error_count"], p["warning_count"]) for p in body["points"]]
    assert counts == [(30, 3, 1), (30, 11, 2), (30, 0, 0)]
    starts = [point["window_start"] for point in body["points"]]
    assert [start[11:16] for start in starts] == ["10:15", "10:16", "10:17"]


def test_the_timeline_lists_anomalies_and_incident_ranges(world: World) -> None:
    body = world.client.get(f"/api/v1/jobs/{world.job_id}/timeline").json()

    assert [item["service"] for item in body["anomalies"]] == ["api-gateway", "orders-api"]
    first = body["anomalies"][0]
    assert first["metric"] == "error_count"
    assert first["observed_value"] == 6.0
    assert first["baseline_value"] == 1.0
    assert first["severity"] == "medium"
    assert [item["title"] for item in body["incidents"]] == ["Test incident"]
    assert body["incidents"][0]["end_time"].startswith("2026-03-01T10:17:00")


def test_the_timeline_of_an_unknown_job_gives_a_404(world: World) -> None:
    response = world.client.get("/api/v1/jobs/99999/timeline")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_the_timeline_of_a_job_without_windows_is_empty(world: World) -> None:
    body = world.client.get(f"/api/v1/jobs/{world.other_job_id}/timeline").json()

    assert body["window_seconds"] is None
    assert body["points"] == []
    assert body["anomalies"] == []
    assert [item["title"] for item in body["incidents"]] == ["Other incident"]
