"""Tests for the DELETE /api/v1/uploads/{id} endpoint."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import Settings, get_settings
from app.main import create_app

CONTENT = b"2026-01-01 12:00:00 INFO app started\n2026-01-01 12:00:01 ERROR boom\n"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings that keep every file inside a temporary folder."""
    return Settings(data_dir=tmp_path, max_upload_size_mb=1, _env_file=None)


@pytest.fixture
def api(
    db_session: Session, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """A test client using the test database and settings. There is no worker, so a job that
    is queued stays queued."""
    monkeypatch.setenv("LOGLENS_MAX_UPLOAD_SIZE_MB", "1")
    get_settings.cache_clear()

    app = create_app(start_worker=False)
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client

    get_settings.cache_clear()


def upload(api: TestClient) -> Response:
    return api.post("/api/v1/uploads", files={"file": ("app.log", CONTENT, "text/plain")})


def saved_files(settings: Settings) -> list[Path]:
    return list((settings.data_dir / "uploads").glob("*"))


def test_delete_removes_the_upload_and_its_file(api: TestClient, settings: Settings) -> None:
    upload_id = upload(api).json()["id"]
    assert len(saved_files(settings)) == 1

    response = api.delete(f"/api/v1/uploads/{upload_id}")

    assert response.status_code == 204
    assert response.content == b""
    assert api.get(f"/api/v1/uploads/{upload_id}").status_code == 404
    assert saved_files(settings) == []


def test_deleting_an_unknown_upload_returns_404(api: TestClient) -> None:
    response = api.delete("/api/v1/uploads/999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "UPLOAD_NOT_FOUND"


def test_delete_is_refused_while_an_analysis_is_queued(
    api: TestClient, settings: Settings
) -> None:
    upload_id = upload(api).json()["id"]
    assert api.post(f"/api/v1/uploads/{upload_id}/analyze").status_code == 202

    response = api.delete(f"/api/v1/uploads/{upload_id}")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "UPLOAD_BUSY"
    # Still there.
    assert api.get(f"/api/v1/uploads/{upload_id}").status_code == 200
    assert len(saved_files(settings)) == 1


def test_the_same_file_can_be_uploaded_again_after_deleting_it(api: TestClient) -> None:
    first = upload(api)
    api.delete(f"/api/v1/uploads/{first.json()['id']}")

    again = upload(api)

    assert first.status_code == 201
    assert again.status_code == 201  # a new record, not "already have it" (200)