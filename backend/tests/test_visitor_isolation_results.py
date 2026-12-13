"""Results, explanations and reports belong to the visitor who owns the analysis.

Every endpoint is attacked by a visitor with a session of their own and by a browser with no
session at all. Both must get "not found", and the AI model must never be asked.
"""

from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from test_results_api import World

from app.api.explanations import get_llm_client
from app.db.models import AnalysisJob, LlmExplanation, Visitor
from app.services.visitors import COOKIE_NAME, hash_token

OTHER_TOKEN = "somebody-elses-secret"

# (method, path, the error code a stranger must get)
ENDPOINTS = [
    ("GET", "/api/v1/jobs/{job}/incidents", "JOB_NOT_FOUND"),
    ("GET", "/api/v1/jobs/{job}/timeline", "JOB_NOT_FOUND"),
    ("GET", "/api/v1/jobs/{job}/report", "JOB_NOT_FOUND"),
    ("GET", "/api/v1/incidents/{incident}", "INCIDENT_NOT_FOUND"),
    ("GET", "/api/v1/incidents/{incident}/explanation", "INCIDENT_NOT_FOUND"),
    ("POST", "/api/v1/incidents/{incident}/explanation", "INCIDENT_NOT_FOUND"),
]


class CountingModel:
    """A fake AI model that only counts how often it is asked."""

    model = "fake-model"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        self.calls += 1
        return "{}"


@pytest.fixture
def world(tmp_path: Any) -> World:
    """The owner's world (see test_results_api), with a second visitor and a finished job."""
    world = World(tmp_path)
    with world.factory() as session:
        job = session.get(AnalysisJob, world.job_id)
        assert job is not None
        job.status = "completed"
        job.finished_at = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
        session.add(Visitor(token_hash=hash_token(OTHER_TOKEN)))
        session.commit()
    return world


@pytest.fixture
def model(world: World) -> CountingModel:
    counting = CountingModel()
    world.client.app.dependency_overrides[get_llm_client] = lambda: counting
    return counting


def browser_of(world: World, token: str | None) -> TestClient:
    """Another browser on the same server. token=None means no session cookie at all."""
    client = TestClient(world.client.app)
    if token is not None:
        client.cookies.set(COOKIE_NAME, token)
    return client


def path_for(world: World, template: str) -> str:
    return template.format(job=world.job_id, incident=world.incident_id)


@pytest.mark.parametrize("token", [OTHER_TOKEN, None], ids=["other-visitor", "no-session"])
@pytest.mark.parametrize(("method", "template", "code"), ENDPOINTS)
def test_a_stranger_gets_not_found_everywhere(
    world: World, model: CountingModel, token: str | None, method: str, template: str, code: str
) -> None:
    stranger = browser_of(world, token)

    response = stranger.request(method, path_for(world, template))

    assert response.status_code == 404
    assert response.json()["error"]["code"] == code
    assert "Test incident" not in response.text  # nothing of the owner's data leaks
    assert model.calls == 0  # the AI model was never asked
    with world.factory() as session:
        stored = session.scalar(select(func.count()).select_from(LlmExplanation))
    assert stored == 0  # and nothing was stored


def test_the_owner_still_reads_everything(world: World) -> None:
    for method, template, _ in ENDPOINTS:
        if method == "GET":
            response = world.client.get(path_for(world, template))
            assert response.status_code == 200, template


@pytest.mark.parametrize("token", [OTHER_TOKEN, None], ids=["other-visitor", "no-session"])
def test_a_stranger_cannot_tell_a_running_job_from_a_missing_one(
    world: World, token: str | None
) -> None:
    # The owner's second job is still queued: the owner would get 409 "not ready" ...
    owner = world.client.get(f"/api/v1/jobs/{world.other_job_id}/report")
    assert owner.status_code == 409

    # ... but a stranger must get exactly the same answer as for a job that does not exist.
    stranger = browser_of(world, token)
    real = stranger.get(f"/api/v1/jobs/{world.other_job_id}/report")
    missing = stranger.get("/api/v1/jobs/99999/report")

    assert real.status_code == missing.status_code == 404
    assert real.json()["error"]["code"] == missing.json()["error"]["code"] == "JOB_NOT_FOUND"
