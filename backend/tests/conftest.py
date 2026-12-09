"""Shared pytest fixtures."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

# Importing the models registers their tables with Base.
import app.db.models
from app.db.base import Base
from app.db.session import create_db_engine, create_session_factory
from app.main import app


@pytest.fixture
def client() -> TestClient:
    """Return a test client that calls the app in-process (no server needed)."""
    return TestClient(app)


@pytest.fixture
def db_session(tmp_path: Path) -> Iterator[Session]:
    """A database session connected to a fresh, empty database file.

    Each test gets its own file in a temporary folder, which pytest deletes later.
    """
    database_file = (tmp_path / "test.db").as_posix()
    engine = create_db_engine(f"sqlite:///{database_file}")
    Base.metadata.create_all(engine)  # create all tables (tests only; the app will use migrations)

    session_factory = create_session_factory(engine)
    with session_factory() as session:
        yield session

    engine.dispose()
