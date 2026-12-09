"""Tests that the migrations build the database correctly."""

from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import inspect

from app.db import models  # noqa: F401  (registers the tables with Base)
from app.db.base import Base
from app.db.session import create_db_engine

# alembic.ini lives in the backend folder, one level above the tests folder.
BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def database_url(tmp_path: Path) -> str:
    """The address of a new, empty database file."""
    return f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"


def make_alembic_config(database_url: str) -> Config:
    """Alembic settings that point at the given database."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url)
    config.attributes["configure_logger"] = False  # keep the test run's logging untouched
    return config


def table_names(database_url: str) -> list[str]:
    """The names of all tables in the database."""
    engine = create_db_engine(database_url)
    names = inspect(engine).get_table_names()
    engine.dispose()
    return names


def test_upgrade_creates_the_tables(database_url: str) -> None:
    command.upgrade(make_alembic_config(database_url), "head")

    names = table_names(database_url)
    assert "uploads" in names
    assert "alembic_version" in names


def test_models_and_migrations_agree(database_url: str) -> None:
    command.upgrade(make_alembic_config(database_url), "head")

    engine = create_db_engine(database_url)
    with engine.connect() as connection:
        migration_context = MigrationContext.configure(connection)
        differences = compare_metadata(migration_context, Base.metadata)
    engine.dispose()

    # An empty list means the models and the migrations describe the same database.
    # If this fails, a model was changed without writing a migration for it.
    assert differences == []


def test_downgrade_removes_the_tables(database_url: str) -> None:
    config = make_alembic_config(database_url)
    command.upgrade(config, "head")

    command.downgrade(config, "base")

    assert "uploads" not in table_names(database_url)
