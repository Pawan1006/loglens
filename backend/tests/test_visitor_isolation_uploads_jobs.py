"""Uploads and jobs belong to the visitor who made them: nobody else can see or touch them."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import Settings, get_settings
from app.db.models import Visitor
from app.main import create_app
from app.services.visitors import COOKIE_NAME

LOG = b"2026-03-01T10:00:00Z INFO app: hello\n"
OTHER_LOG = b"2026-03-01T10:00:01Z INFO app: another line\n"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "data"
    (data_dir / "uploads").mkdir(parents=True)
    return Settings(data_dir=data_dir, run_worker=False)


@pytest.fixture
def browser(db_session: Session, settings: Settings) -> Callable[[], TestClient]:
    """Each call gives a new browser: its own cookies, the same server and database."""

    def new_browser() -> TestClient:
        app = create_app(start_worker=False)
        app.dependency_overrides[get_db] = lambda: db_session
        app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(app)

    return new_browser


def upload(client: TestClient, content: bytes = LOG, name: str = "a.log"):
    return client.post(
        "/api/v1/uploads",
        files={"file": (name, content, "text/plain")},
        data={"source_timezone": "UTC"},
    )


def test_the_first_upload_starts_a_session(browser: Callable[[], TestClient]) -> None:
    client = browser()

    first = upload(client)
    second = upload(client, OTHER_LOG, "b.log")

    assert first.status_code == 201
    assert f"{COOKIE_NAME}=" in first.headers["set-cookie"]
    assert second.status_code == 201
    assert "set-cookie" not in second.headers  # the session already exists


def test_each_visitor_lists_only_their_own_uploads(browser: Callable[[], TestClient]) -> None:
    alice, bob = browser(), browser()
    alice_id = upload(alice, LOG, "alice.log").json()["id"]
    bob_id = upload(bob, OTHER_LOG, "bob.log").json()["id"]

    assert [item["id"] for item in alice.get("/api/v1/uploads").json()] == [alice_id]
    assert [item["id"] for item in bob.get("/api/v1/uploads").json()] == [bob_id]


def test_a_browser_without_a_session_sees_nothing(browser: Callable[[], TestClient]) -> None:
    owner, stranger = browser(), browser()
    upload_id = upload(owner).json()["id"]

    assert stranger.get("/api/v1/uploads").json() == []
    assert stranger.get(f"/api/v1/uploads/{upload_id}").status_code == 404


def test_another_visitor_cannot_read_analyze_list_or_delete_an_upload(
    browser: Callable[[], TestClient],
) -> None:
    alice, bob = browser(), browser()
    upload_id = upload(alice).json()["id"]
    upload(bob, OTHER_LOG, "bob.log")  # Bob has a session of his own

    attempts = [
        ("GET", f"/api/v1/uploads/{upload_id}"),
        ("POST", f"/api/v1/uploads/{upload_id}/analyze"),
        ("GET", f"/api/v1/uploads/{upload_id}/jobs"),
        ("DELETE", f"/api/v1/uploads/{upload_id}"),
    ]
    for method, path in attempts:
        response = bob.request(method, path)
        assert response.status_code == 404, path
        assert response.json()["error"]["code"] == "UPLOAD_NOT_FOUND", path

    # Nothing happened to Alice's upload, and no job was created for it.
    assert alice.get(f"/api/v1/uploads/{upload_id}").status_code == 200
    assert alice.get(f"/api/v1/uploads/{upload_id}/jobs").json() == []


def test_the_same_file_from_two_visitors_makes_two_separate_uploads(
    browser: Callable[[], TestClient],
) -> None:
    alice, bob = browser(), browser()

    alice_first = upload(alice)
    bob_first = upload(bob)
    alice_again = upload(alice)

    assert alice_first.status_code == 201
    assert bob_first.status_code == 201  # not 200: Bob must not learn that Alice has this file
    assert bob_first.json()["id"] != alice_first.json()["id"]
    assert alice_again.status_code == 200  # the same visitor still gets "already uploaded"
    assert alice_again.json()["id"] == alice_first.json()["id"]


def test_another_visitor_cannot_read_a_job(browser: Callable[[], TestClient]) -> None:
    alice, bob = browser(), browser()
    upload_id = upload(alice).json()["id"]
    job = alice.post(f"/api/v1/uploads/{upload_id}/analyze")
    assert job.status_code == 202
    job_id = job.json()["id"]
    upload(bob, OTHER_LOG, "bob.log")

    hidden = bob.get(f"/api/v1/jobs/{job_id}")

    assert hidden.status_code == 404
    assert hidden.json()["error"]["code"] == "JOB_NOT_FOUND"
    assert alice.get(f"/api/v1/jobs/{job_id}").status_code == 200


def test_deleting_an_upload_keeps_the_visitor_and_the_other_uploads(
    browser: Callable[[], TestClient], db_session: Session
) -> None:
    alice, bob = browser(), browser()
    alice_id = upload(alice).json()["id"]
    bob_id = upload(bob).json()["id"]  # the very same file

    assert alice.delete(f"/api/v1/uploads/{alice_id}").status_code == 204

    assert alice.get(f"/api/v1/uploads/{alice_id}").status_code == 404
    assert bob.get(f"/api/v1/uploads/{bob_id}").status_code == 200
    assert db_session.scalar(select(func.count()).select_from(Visitor)) == 2


def test_a_forged_cookie_starts_a_new_session(browser: Callable[[], TestClient]) -> None:
    client = browser()
    client.cookies.set(COOKIE_NAME, "a-secret-somebody-made-up")

    response = upload(client)

    assert response.status_code == 201
    assert f"{COOKIE_NAME}=" in response.headers["set-cookie"]
