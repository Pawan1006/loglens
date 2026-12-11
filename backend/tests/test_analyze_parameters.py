"""Tests for the options of the analyze endpoint."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.db.models import Upload
from app.main import create_app


@pytest.fixture
def api(db_session: Session) -> Iterator[TestClient]:
    """A test client on the test database. The worker is off, so jobs stay queued."""
    app = create_app(start_worker=False)
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as client:
        yield client


def make_upload(session: Session) -> Upload:
    upload = Upload(
        filename="test.log",
        stored_path="uploads/test.upload",
        size_bytes=1,
        sha256="0" * 64,
    )
    session.add(upload)
    session.commit()
    return upload


def test_the_window_size_can_be_chosen(api: TestClient, db_session: Session) -> None:
    upload = make_upload(db_session)

    response = api.post(f"/api/v1/uploads/{upload.id}/analyze", json={"window_seconds": 30})

    assert response.status_code == 202
    assert response.json()["parameters"] == {"window_seconds": 30}


def test_without_a_body_no_parameters_are_stored_yet(api: TestClient, db_session: Session) -> None:
    upload = make_upload(db_session)

    response = api.post(f"/api/v1/uploads/{upload.id}/analyze")

    assert response.status_code == 202
    assert response.json()["parameters"] is None  # the worker fills in the defaults


@pytest.mark.parametrize("window_seconds", [0, 4000])
def test_a_window_size_out_of_range_is_rejected(
    api: TestClient, db_session: Session, window_seconds: int
) -> None:
    upload = make_upload(db_session)

    response = api.post(
        f"/api/v1/uploads/{upload.id}/analyze", json={"window_seconds": window_seconds}
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
