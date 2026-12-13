"""Per-visitor limits: uploads, and analyses waiting or running."""

from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import Settings, get_settings
from app.main import create_app
from app.services import jobs, limits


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


def upload(client: TestClient, number: int):
    """Upload a small file. Different numbers make different files."""
    content = f"2026-03-01T10:00:00Z INFO app: line {number}\n".encode()
    return client.post(
        "/api/v1/uploads",
        files={"file": (f"file{number}.log", content, "text/plain")},
        data={"source_timezone": "UTC"},
    )


def stored_files(settings: Settings) -> list[Path]:
    return [path for path in (settings.data_dir / "uploads").rglob("*") if path.is_file()]


def test_the_upload_limit_stops_new_files_and_leaves_nothing_on_disk(
    browser: Callable[[], TestClient], settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(limits, "MAX_UPLOADS_PER_VISITOR", 2)
    alice, bob = browser(), browser()
    first = upload(alice, 1)
    assert upload(alice, 2).status_code == 201

    refused = upload(alice, 3)

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "UPLOAD_LIMIT_REACHED"
    assert len(stored_files(settings)) == 2  # the refused file was removed again
    assert upload(alice, 1).status_code == 200  # a file Alice already has is not "new"
    assert upload(bob, 3).status_code == 201  # the limit is per visitor

    # Deleting an upload frees a slot.
    assert alice.delete(f"/api/v1/uploads/{first.json()['id']}").status_code == 204
    assert upload(alice, 3).status_code == 201


def test_the_analysis_limit_is_fair_and_still_allows_asking_again(
    browser: Callable[[], TestClient],
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(limits, "MAX_ACTIVE_JOBS_PER_VISITOR", 1)
    alice, bob = browser(), browser()
    alice_first = upload(alice, 1).json()["id"]
    alice_second = upload(alice, 2).json()["id"]
    bob_upload = upload(bob, 3).json()["id"]

    job = alice.post(f"/api/v1/uploads/{alice_first}/analyze")
    refused = alice.post(f"/api/v1/uploads/{alice_second}/analyze")
    again = alice.post(f"/api/v1/uploads/{alice_first}/analyze")
    bobs = bob.post(f"/api/v1/uploads/{bob_upload}/analyze")

    assert job.status_code == 202
    assert refused.status_code == 429
    assert refused.json()["error"]["code"] == "TOO_MANY_ANALYSES"
    assert again.status_code == 202
    assert again.json()["id"] == job.json()["id"]  # asking again returns the same job
    assert bobs.status_code == 202  # Alice's queue does not block Bob

    # When Alice's first analysis is over, she can start the next one.
    jobs.claim_next_job(db_session)  # the oldest waiting job is Alice's
    jobs.complete_job(db_session, job.json()["id"])
    assert alice.post(f"/api/v1/uploads/{alice_second}/analyze").status_code == 202
