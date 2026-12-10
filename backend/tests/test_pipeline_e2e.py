"""End-to-end tests: upload through the API, let the real worker run the job, check the database.

Nothing is faked except where the data lives (a temporary folder and database file): the HTTP
endpoints, the job queue, the worker thread, the parser and the database all run for real.
"""

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app import main as main_module
from app.api.deps import get_db
from app.core.config import get_settings

# Importing the models package makes sure every table is known to Base.
from app.db import models  # noqa: F401
from app.db.base import Base
from app.db.models.log_entry import LogEntry
from app.db.models.parse_error import ParseError
from app.db.session import create_db_engine, create_session_factory
from app.main import create_app

# tests -> backend -> repository root -> datasets/samples
SAMPLES = Path(__file__).resolve().parents[2] / "datasets" / "samples"

# (file, detected format, number of entries). The numbers come from the real run in Step 27.
SAMPLE_FILES = [
    ("bad_deploy.jsonl", "jsonl", 2655),
    ("db_timeout.jsonl", "jsonl", 2806),
    ("normal_baseline.jsonl", "jsonl", 2676),
    ("storage_outage.log", "text", 2084),
]


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    """A session factory for a fresh SQLite file with all tables created."""
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'e2e.db').as_posix()}")
    Base.metadata.create_all(engine)
    yield create_session_factory(engine)
    engine.dispose()


@pytest.fixture
def client(
    tmp_path: Path, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """The whole app, with the worker ON, keeping its data in the temporary folder."""
    monkeypatch.setenv("LOGLENS_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    # The worker (started by the app) and the endpoints use the same test database.
    monkeypatch.setattr(main_module, "get_session_factory", lambda: factory)

    def get_test_db() -> Iterator[Session]:
        with factory() as session:
            yield session

    app = create_app()  # start_worker=True: the real worker thread runs
    app.dependency_overrides[get_db] = get_test_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        get_settings.cache_clear()


def upload_file(client: TestClient, name: str, content: bytes) -> dict[str, Any]:
    """Upload a file through the API and return the upload record."""
    response = client.post(
        "/api/v1/uploads", files={"file": (name, content, "application/octet-stream")}
    )
    assert response.status_code == 201
    return response.json()


def analyze(client: TestClient, upload_id: int) -> dict[str, Any]:
    """Queue an analysis through the API and return the job record."""
    response = client.post(f"/api/v1/uploads/{upload_id}/analyze")
    assert response.status_code == 202
    return response.json()


def wait_for_job(client: TestClient, job_id: int, timeout: float = 30.0) -> dict[str, Any]:
    """Ask for the job until it has finished (completed or failed)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in ("completed", "failed"):
            return job
        time.sleep(0.1)
    pytest.fail(f"Job {job_id} did not finish within {timeout} seconds.")


def count_rows(factory: sessionmaker[Session], model: Any, upload_id: int) -> int:
    """How many rows of this table belong to the upload."""
    with factory() as session:
        query = select(func.count()).select_from(model).where(model.upload_id == upload_id)
        return session.scalar(query) or 0


@pytest.mark.parametrize(("name", "file_format", "entry_count"), SAMPLE_FILES)
def test_a_sample_goes_through_the_whole_pipeline(
    client: TestClient,
    factory: sessionmaker[Session],
    name: str,
    file_format: str,
    entry_count: int,
) -> None:
    upload = upload_file(client, name, (SAMPLES / name).read_bytes())

    job = wait_for_job(client, analyze(client, upload["id"])["id"])

    assert job["status"] == "completed"
    assert job["progress"] == 100
    assert job["error_message"] is None
    assert job["started_at"] is not None
    assert job["finished_at"] is not None

    stored = client.get(f"/api/v1/uploads/{upload['id']}").json()
    assert stored["status"] == "ingested"
    assert stored["format"] == file_format
    assert count_rows(factory, LogEntry, upload["id"]) == entry_count
    assert count_rows(factory, ParseError, upload["id"]) == 0


def test_a_file_without_readable_entries_fails_with_a_readable_message(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    content = b'{"message": "no time"}\n' * 10
    upload = upload_file(client, "unreadable.jsonl", content)

    job = wait_for_job(client, analyze(client, upload["id"])["id"])

    assert job["status"] == "failed"
    assert "No log entries could be read" in job["error_message"]
    assert client.get(f"/api/v1/uploads/{upload['id']}").json()["status"] == "failed"
    assert count_rows(factory, LogEntry, upload["id"]) == 0
    assert count_rows(factory, ParseError, upload["id"]) == 10  # kept, so the user can see why


def test_analyzing_again_replaces_the_rows_instead_of_doubling_them(
    client: TestClient, factory: sessionmaker[Session]
) -> None:
    name = "bad_deploy.jsonl"
    upload = upload_file(client, name, (SAMPLES / name).read_bytes())
    first = wait_for_job(client, analyze(client, upload["id"])["id"])

    second_job = analyze(client, upload["id"])  # the first job is over, so this is a new one
    second = wait_for_job(client, second_job["id"])

    assert second_job["id"] != first["id"]
    assert (first["status"], second["status"]) == ("completed", "completed")
    assert count_rows(factory, LogEntry, upload["id"]) == 2655  # not 5310
