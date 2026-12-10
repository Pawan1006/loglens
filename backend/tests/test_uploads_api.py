"""Tests for the upload endpoints."""

import hashlib
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.core.config import Settings, get_settings
from app.db.models import Upload
from app.main import create_app

CONTENT = b"2026-01-01 12:00:00 INFO app started\n2026-01-01 12:00:01 ERROR boom\n"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings that keep every file inside a temporary folder and allow only 1 MB."""
    return Settings(data_dir=tmp_path, max_upload_size_mb=1, _env_file=None)


@pytest.fixture
def api(db_session: Session, settings: Settings) -> Iterator[TestClient]:
    """A test client whose app uses the test database and the test settings."""
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client


def upload(
    api: TestClient, content: bytes = CONTENT, name: str = "app.log", **form: str
) -> Response:
    """Send a file to the upload endpoint (extra keyword arguments become form fields)."""
    return api.post(
        "/api/v1/uploads",
        files={"file": (name, content, "text/plain")},
        data=form,
    )


def count_uploads(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Upload)) or 0


def saved_files(settings: Settings) -> list[Path]:
    """Every file currently in the uploads folder."""
    return list((settings.data_dir / "uploads").glob("*"))


def test_upload_saves_the_file_and_creates_a_row(
    api: TestClient, db_session: Session, settings: Settings
) -> None:
    response = upload(api)

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "app.log"
    assert body["size_bytes"] == len(CONTENT)
    assert body["sha256"] == hashlib.sha256(CONTENT).hexdigest()
    assert body["status"] == "stored"
    assert body["source_timezone"] == "UTC"
    assert body["format"] is None  # detected later, in the parsing step

    row = db_session.get(Upload, body["id"])
    assert row is not None
    assert (settings.data_dir / row.stored_path).read_bytes() == CONTENT


def test_response_does_not_reveal_the_server_path(api: TestClient) -> None:
    body = upload(api).json()

    assert "stored_path" not in body


def test_timezone_can_be_given(api: TestClient) -> None:
    response = upload(api, source_timezone="Asia/Kolkata")

    assert response.status_code == 201
    assert response.json()["source_timezone"] == "Asia/Kolkata"


def test_unknown_timezone_is_rejected_before_saving(
    api: TestClient, db_session: Session, settings: Settings
) -> None:
    response = upload(api, source_timezone="Not/AZone")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_TIMEZONE"
    assert saved_files(settings) == []
    assert count_uploads(db_session) == 0


def test_too_large_file_is_rejected(
    api: TestClient, db_session: Session, settings: Settings
) -> None:
    too_big = b"x" * (settings.max_upload_size_bytes + 1)

    response = upload(api, too_big)

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"
    assert saved_files(settings) == []  # the partial file was removed
    assert count_uploads(db_session) == 0


def test_empty_file_is_rejected(api: TestClient, db_session: Session, settings: Settings) -> None:
    response = upload(api, b"", name="empty.log")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "EMPTY_FILE"
    assert saved_files(settings) == []
    assert count_uploads(db_session) == 0


def test_missing_file_is_a_validation_error(api: TestClient) -> None:
    response = api.post("/api/v1/uploads")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_get_one_upload(api: TestClient) -> None:
    created = upload(api).json()

    response = api.get(f"/api/v1/uploads/{created['id']}")

    assert response.status_code == 200
    assert response.json() == created


def test_unknown_upload_returns_404(api: TestClient) -> None:
    response = api.get("/api/v1/uploads/999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "UPLOAD_NOT_FOUND"


def test_list_returns_newest_first_and_respects_limit(api: TestClient) -> None:
    for name in ("a.log", "b.log", "c.log"):
        upload(api, name=name)

    everything = api.get("/api/v1/uploads").json()
    limited = api.get("/api/v1/uploads", params={"limit": 2}).json()

    assert [item["filename"] for item in everything] == ["c.log", "b.log", "a.log"]
    assert [item["filename"] for item in limited] == ["c.log", "b.log"]


def test_list_limit_must_be_at_least_one(api: TestClient) -> None:
    response = api.get("/api/v1/uploads", params={"limit": 0})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
