"""Tests for the job endpoints, and for starting the worker with the app."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import main as main_module
from app.api.deps import get_db
from app.core.config import get_settings
from app.db.models import Upload, Visitor
from app.db.models.analysis_job import AnalysisJob
from app.db.session import create_session_factory
from app.main import create_app
from app.services import jobs
from app.services.visitors import COOKIE_NAME, hash_token

TOKEN = "a-test-session-secret"


@pytest.fixture
def visitor(db_session: Session) -> Visitor:
    """The person using the API in these tests."""
    person = Visitor(token_hash=hash_token(TOKEN))
    db_session.add(person)
    db_session.commit()
    return person


@pytest.fixture
def api(db_session: Session, visitor: Visitor) -> Iterator[TestClient]:
    """A test client on the test database, signed in as the visitor above.

    The worker is off, so jobs stay queued.
    """
    app = create_app(start_worker=False)
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:
        client.cookies.set(COOKIE_NAME, TOKEN)
        yield client


def make_upload(session: Session, visitor: Visitor) -> Upload:
    upload = Upload(
        visitor_id=visitor.id,
        filename="test.log",
        stored_path="uploads/test.upload",
        size_bytes=1,
        sha256="0" * 64,
    )
    session.add(upload)
    session.commit()
    return upload


def count_jobs(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(AnalysisJob)) or 0


def test_analyze_queues_a_job(api: TestClient, db_session: Session, visitor: Visitor) -> None:
    upload = make_upload(db_session, visitor)

    response = api.post(f"/api/v1/uploads/{upload.id}/analyze")

    assert response.status_code == 202
    body = response.json()
    assert body["upload_id"] == upload.id
    assert body["status"] == "queued"
    assert body["progress"] == 0
    assert body["stage"] is None
    assert body["error_message"] is None
    assert body["started_at"] is None
    assert body["finished_at"] is None
    assert count_jobs(db_session) == 1


def test_analyzing_twice_returns_the_same_job(
    api: TestClient, db_session: Session, visitor: Visitor
) -> None:
    upload = make_upload(db_session, visitor)

    first = api.post(f"/api/v1/uploads/{upload.id}/analyze").json()
    second = api.post(f"/api/v1/uploads/{upload.id}/analyze").json()

    assert second["id"] == first["id"]
    assert count_jobs(db_session) == 1


def test_analyzing_an_unknown_upload_returns_404(api: TestClient) -> None:
    response = api.post("/api/v1/uploads/999/analyze")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "UPLOAD_NOT_FOUND"


def test_get_one_job(api: TestClient, db_session: Session, visitor: Visitor) -> None:
    upload = make_upload(db_session, visitor)
    created = api.post(f"/api/v1/uploads/{upload.id}/analyze").json()

    response = api.get(f"/api/v1/jobs/{created['id']}")

    assert response.status_code == 200
    assert response.json() == created


def test_unknown_job_returns_404(api: TestClient) -> None:
    response = api.get("/api/v1/jobs/999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_job_id_must_be_a_number(api: TestClient) -> None:
    response = api.get("/api/v1/jobs/abc")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_jobs_of_an_upload_are_listed_newest_first(
    api: TestClient, db_session: Session, visitor: Visitor
) -> None:
    upload = make_upload(db_session, visitor)
    first = api.post(f"/api/v1/uploads/{upload.id}/analyze").json()
    jobs.claim_next_job(db_session)
    jobs.complete_job(db_session, first["id"])  # the first run is over
    second = api.post(f"/api/v1/uploads/{upload.id}/analyze").json()

    listed = api.get(f"/api/v1/uploads/{upload.id}/jobs").json()

    assert second["id"] != first["id"]
    assert [job["id"] for job in listed] == [second["id"], first["id"]]
    assert listed[1]["status"] == "completed"


def test_listing_jobs_of_an_unknown_upload_returns_404(api: TestClient) -> None:
    response = api.get("/api/v1/uploads/999/jobs")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "UPLOAD_NOT_FOUND"


# --- The worker starts and stops with the app ---


def test_the_worker_starts_and_stops_with_the_app(
    db_session: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = create_session_factory(db_session.get_bind())
    monkeypatch.setattr(main_module, "get_session_factory", lambda: factory)
    monkeypatch.setenv("LOGLENS_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        app = create_app()

        with TestClient(app):
            background = app.state.worker
            assert background is not None
            assert background.is_running

        assert not background.is_running  # stopped when the app shut down
    finally:
        get_settings.cache_clear()


def test_the_worker_can_be_turned_off_by_a_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOGLENS_RUN_WORKER", "false")
    get_settings.cache_clear()
    try:
        app = create_app()

        with TestClient(app):
            assert app.state.worker is None
    finally:
        get_settings.cache_clear()
