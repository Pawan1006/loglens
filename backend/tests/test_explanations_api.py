"""Tests for the explanation endpoints (a fake LLM client, a temporary database)."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select

from app.api.deps import get_db
from app.api.explanations import get_llm_client
from app.db import models  # noqa: F401  (importing registers every table)
from app.db.base import Base
from app.db.models import Hypothesis, Incident, LlmExplanation, Upload, Visitor
from app.db.session import create_session_factory
from app.explain.ollama_client import LlmError
from app.main import create_app
from app.services import jobs
from app.services.visitors import COOKIE_NAME, hash_token

TOKEN = "a-test-session-secret"

SIGNALS = [
    {"signal": "trace_first", "value": 0.88, "weight": 0.5, "contribution": 0.44, "detail": ""},
    {"signal": "earliest_onset", "value": 1.0, "weight": 0.3, "contribution": 0.3, "detail": ""},
    {"signal": "detector_flagged", "value": 1.0, "weight": 0.2, "contribution": 0.2, "detail": ""},
]
EVIDENCE = {
    "services": [
        {"service": "orders-api", "anomalies": 4, "problem_entries": 30},
        {"service": "api-gateway", "anomalies": 4, "problem_entries": 33},
    ],
    "clusters": [],
    "traces": {},
}

GOOD = (
    "LogLens found an incident between 10:15 and 10:21 UTC. The most likely root cause is "
    "orders-api, as a ranked hypothesis, not proof. In 88% of the failing traces the first "
    "problem appeared in orders-api, and the anomaly detector flagged it."
)
BAD = "The incident was serious and several things went wrong at the same time."
UNREACHABLE = "Ollama could not be reached, or took too long."


def answer(text: str) -> str:
    return json.dumps({"narrative": text})


class FakeClient:
    """Answers from a list (an Exception in the list is raised) and remembers what it was asked."""

    def __init__(self, answers: list[str | Exception]) -> None:
        self.model = "fake-model"
        self.answers = list(answers)
        self.users: list[str] = []

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        self.users.append(user)
        reply = self.answers.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class World:
    """A test app with a temporary database holding one incident."""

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
        self.incident_id = self.make_incident()

        self.application = create_app(start_worker=False)

        def override_db() -> Any:
            with self.factory() as session:
                yield session

        self.application.dependency_overrides[get_db] = override_db
        self.client = TestClient(self.application)
        self.client.cookies.set(COOKIE_NAME, TOKEN)  # signed in as that visitor

    def make_incident(self) -> int:
        with self.factory() as session:
            upload = Upload(
                visitor_id=self.visitor_id,
                filename="a.log",
                stored_path="uploads/a.log",
                size_bytes=1,
                sha256="0" * 64,
            )
            session.add(upload)
            session.commit()
            job = jobs.create_job(session, upload.id)
            incident = Incident(
                job_id=job.id,
                title="Test incident",
                severity="medium",
                start_time=datetime(2026, 3, 1, 10, 15, tzinfo=UTC),
                end_time=datetime(2026, 3, 1, 10, 21, tzinfo=UTC),
                affected_services=["orders-api", "api-gateway"],
                evidence=EVIDENCE,
            )
            session.add(incident)
            session.commit()
            incident_id = incident.id
            session.add(
                Hypothesis(
                    incident_id=incident_id,
                    rank=1,
                    root_cause_service="orders-api",
                    description="test",
                    score=0.94,
                    confidence="high",
                    evidence=SIGNALS,
                )
            )
            session.add(
                Hypothesis(
                    incident_id=incident_id,
                    rank=2,
                    root_cause_service="api-gateway",
                    description="test",
                    score=0.5,
                    confidence="low",
                    evidence=[],
                )
            )
            session.commit()
        return incident_id

    def use(self, llm_client: FakeClient) -> None:
        self.application.dependency_overrides[get_llm_client] = lambda: llm_client

    def rows(self) -> list[LlmExplanation]:
        with self.factory() as session:
            return list(session.scalars(select(LlmExplanation).order_by(LlmExplanation.id)))

    def url(self) -> str:
        return f"/api/v1/incidents/{self.incident_id}/explanation"


@pytest.fixture
def world(tmp_path: Any) -> World:
    return World(tmp_path)


def test_an_unknown_incident_gives_a_clean_404(world: World) -> None:
    response = world.client.get("/api/v1/incidents/99999/explanation")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "INCIDENT_NOT_FOUND"


def test_get_returns_the_rule_based_explanation_and_stores_nothing(world: World) -> None:
    response = world.client.get(world.url())

    body = response.json()
    assert response.status_code == 200
    assert body["rule_based"]["top_service"] == "orders-api"
    assert body["facts"][0]["id"] == "E1"
    assert body["ai_paragraph"] is None
    assert body["last_attempt_status"] is None
    assert world.rows() == []


def test_post_stores_an_accepted_paragraph_with_labels(world: World) -> None:
    world.use(FakeClient([answer(GOOD)]))

    response = world.client.post(world.url())

    body = response.json()
    assert response.status_code == 200
    paragraph = body["ai_paragraph"]
    assert paragraph["text"] == GOOD
    assert paragraph["model"] == "fake-model"
    assert paragraph["ai_generated"] is True
    assert "may be wrong" in paragraph["notice"]
    assert body["last_attempt_status"] == "ok"
    assert body["problem"] is None
    [row] = world.rows()
    assert row.status == "ok"
    assert row.grounded is True
    assert row.explanation == GOOD
    assert len(row.prompt_hash) == 64


def test_rejected_answers_are_stored_as_a_fallback(world: World) -> None:
    world.use(FakeClient([answer(BAD), answer(BAD)]))

    response = world.client.post(world.url())

    body = response.json()
    assert body["ai_paragraph"] is None
    assert body["problem"].startswith("The model's answer was rejected")
    assert body["rule_based"]["top_service"] == "orders-api"
    [row] = world.rows()
    assert row.status == "fallback"
    assert row.grounded is False
    assert row.explanation == ""
    assert len(row.prompt_hash) == 64


def test_an_unreachable_model_is_stored_as_failed(world: World) -> None:
    world.use(FakeClient([LlmError(UNREACHABLE)]))

    response = world.client.post(world.url())

    body = response.json()
    assert body["ai_paragraph"] is None
    assert "could not be reached" in body["problem"]
    [row] = world.rows()
    assert row.status == "failed"
    assert row.explanation == ""


def test_post_for_an_unknown_incident_never_asks_the_model(world: World) -> None:
    fake = FakeClient([answer(GOOD)])
    world.use(fake)

    response = world.client.post("/api/v1/incidents/99999/explanation")

    assert response.status_code == 404
    assert fake.users == []
    assert world.rows() == []


def test_get_keeps_showing_the_last_accepted_paragraph_after_a_later_failure(
    world: World,
) -> None:
    world.use(FakeClient([answer(GOOD)]))
    world.client.post(world.url())
    world.use(FakeClient([LlmError(UNREACHABLE)]))
    world.client.post(world.url())

    body = world.client.get(world.url()).json()

    assert body["ai_paragraph"]["text"] == GOOD
    assert body["last_attempt_status"] == "failed"
    assert [row.status for row in world.rows()] == ["ok", "failed"]
