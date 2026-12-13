"""The info endpoint tells people the limits of this server."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.services import limits


def test_info_shows_the_current_limits(client: TestClient) -> None:
    response = client.get("/api/v1/info")

    settings = get_settings()
    assert response.status_code == 200
    assert response.json() == {
        "max_upload_size_mb": settings.max_upload_size_mb,
        "max_uploads_per_visitor": limits.MAX_UPLOADS_PER_VISITOR,
        "max_active_jobs_per_visitor": limits.MAX_ACTIVE_JOBS_PER_VISITOR,
        "session_days": settings.session_days,
        "ai_model": settings.ollama_model,
    }


def test_info_follows_a_changed_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "MAX_UPLOADS_PER_VISITOR", 7)

    assert client.get("/api/v1/info").json()["max_uploads_per_visitor"] == 7


def test_info_does_not_start_a_session(client: TestClient) -> None:
    response = client.get("/api/v1/info")

    assert "set-cookie" not in response.headers
