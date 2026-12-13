"""The upload list tells the frontend what the newest analysis of each upload is."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import Settings, get_settings
from app.main import create_app
from app.services import jobs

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


def upload(client: TestClient, content: bytes, name: str) -> int:
    response = client.post(
        "/api/v1/uploads",
        files={"file": (name, content, "text/plain")},
        data={"source_timezone": "UTC"},
    )
    return response.json()["id"]


def test_an_upload_that_was_never_analyzed_has_no_latest_job(
    browser: Callable[[], TestClient],
) -> None:
    client = browser()
    upload(client, LOG, "a.log")

    [item] = client.get("/api/v1/uploads").json()

    assert item["latest_job"] is None


def test_the_list_shows_the_newest_job_of_each_upload(
    browser: Callable[[], TestClient], db_session: Session
) -> None:
    client = browser()
    analyzed = upload(client, LOG, "analyzed.log")
    untouched = upload(client, OTHER_LOG, "untouched.log")

    first = client.post(f"/api/v1/uploads/{analyzed}/analyze").json()["id"]
    jobs.claim_next_job(db_session)
    jobs.complete_job(db_session, first)
    done = {item["id"]: item for item in client.get("/api/v1/uploads").json()}
    second = client.post(f"/api/v1/uploads/{analyzed}/analyze").json()["id"]
    now = {item["id"]: item for item in client.get("/api/v1/uploads").json()}

    assert done[analyzed]["latest_job"]["id"] == first
    assert done[analyzed]["latest_job"]["status"] == "completed"
    assert done[analyzed]["latest_job"]["finished_at"] is not None
    assert now[analyzed]["latest_job"]["id"] == second  # the newest job wins
    assert now[analyzed]["latest_job"]["status"] == "queued"
    assert now[untouched]["latest_job"] is None


def test_the_other_visitors_jobs_never_show_up(browser: Callable[[], TestClient]) -> None:
    alice, bob = browser(), browser()
    alice_upload = upload(alice, LOG, "a.log")
    alice.post(f"/api/v1/uploads/{alice_upload}/analyze")
    bob_upload = upload(bob, LOG, "b.log")  # the very same file

    [bob_item] = bob.get("/api/v1/uploads").json()

    assert bob_item["id"] == bob_upload
    assert bob_item["latest_job"] is None
