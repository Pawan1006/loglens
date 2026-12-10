"""Shared FastAPI dependencies."""

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.session import create_db_engine, create_session_factory


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    """Create the database connection once and reuse it for every request."""
    settings = get_settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)  # SQLite needs the folder to exist
    engine = create_db_engine(settings.sqlalchemy_url)
    return create_session_factory(engine)


def get_db() -> Iterator[Session]:
    """Give one request its own database session, and close it afterwards."""
    with get_session_factory()() as session:
        yield session
