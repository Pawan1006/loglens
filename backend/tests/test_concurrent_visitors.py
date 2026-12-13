"""Several visitors use the app at the same time: each one sees only their own data.

The real worker thread runs. It handles one analysis at a time, so analyses of different
visitors are done one after another, never mixed.
"""

import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app import main as main_module
from app.api.deps import get_db
from app.core.config import get_settings

# Importing the models package makes sure every table is known to Base.
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.session import create_db_engine, create_session_factory
from app.main import create_app

# tests -> backend -> repository root -> datasets/samples
SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    """A session factory for a fresh SQLite file with all tables created."""
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'concurrent.db').as_posix()}")
    Base.metadata.create_all(engine)
    yield create_session_factory(engine)
    engine.dispose()


@pytest.fixture
def app_client(
    tmp_path: Path, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """The whole app with the real worker ON, keeping its data in the temporary folder."""
    monkeypatch.setenv("LOGLENS_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    monkeypatch.setattr(main_module, "get_session_factory", lambda: factory)

    def get_test_db() -> Iterator[Session]:
        with factory() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = get_test_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        get_settings.cache_clear()


def upload_file(client: TestClient, name: str, content: bytes) -> dict[str, Any]:
    response = client.post(
        "/api/v1/uploads", files={"file": (name, content, "application/octet-stream")}
    )
    assert response.status_code == 201
    return response.json()


def wait_for_job(client: TestClient, job_id: int, timeout: float = 60.0) -> dict[str, Any]:
    """Ask for the job until it has finished (completed or failed)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(0.1)
    pytest.fail(f"Job {job_id} did not finish within {timeout} seconds.")


def test_two_visitors_analyzing_together_get_their_own_results(app_client: TestClient) -> None:
    alice, bob = app_client, TestClient(app_client.app)  # two browsers, two cookie jars
    alice_upload = upload_file(
        alice, "bad_deploy.jsonl", (SAMPLES / "bad_deploy.jsonl").read_bytes()
    )
    bob_upload = upload_file(bob, "db_timeout.jsonl", (SAMPLES / "db_timeout.jsonl").read_bytes())

    alice_job = alice.post(f"/api/v1/uploads/{alice_upload['id']}/analyze").json()
    bob_job = bob.post(f"/api/v1/uploads/{bob_upload['id']}/analyze").json()  # queued behind
    alice_done = wait_for_job(alice, alice_job["id"])
    bob_done = wait_for_job(bob, bob_job["id"])

    assert alice_done["status"] == bob_done["status"] == "completed"
    # One worker: Bob's analysis only started after Alice's had finished.
    assert datetime.fromisoformat(bob_done["started_at"]) >= datetime.fromisoformat(
        alice_done["finished_at"]
    )

    # Each visitor reads their own results ...
    assert alice.get(f"/api/v1/jobs/{alice_job['id']}/incidents").status_code == 200
    assert bob.get(f"/api/v1/jobs/{bob_job['id']}/timeline").status_code == 200
    assert alice.get(f"/api/v1/jobs/{alice_job['id']}/report").status_code == 200
    # ... and nothing of the other's.
    for stranger, job_id in ((alice, bob_job["id"]), (bob, alice_job["id"])):
        assert stranger.get(f"/api/v1/jobs/{job_id}").status_code == 404
        assert stranger.get(f"/api/v1/jobs/{job_id}/incidents").status_code == 404
        assert stranger.get(f"/api/v1/jobs/{job_id}/report").status_code == 404
    assert [item["id"] for item in alice.get("/api/v1/uploads").json()] == [alice_upload["id"]]
    assert [item["id"] for item in bob.get("/api/v1/uploads").json()] == [bob_upload["id"]]


def test_many_visitors_uploading_at_once_each_see_only_their_own(app_client: TestClient) -> None:
    app = app_client.app

    def visit(number: int) -> tuple[TestClient, int]:
        browser = TestClient(app)
        content = f"2026-03-01T10:00:00Z INFO app: visitor {number}\n".encode()
        return browser, upload_file(browser, f"visitor{number}.log", content)["id"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        visits = list(pool.map(visit, range(6)))

    assert len({upload_id for _, upload_id in visits}) == 6
    for browser, upload_id in visits:
        listed = browser.get("/api/v1/uploads").json()
        assert [item["id"] for item in listed] == [upload_id]
