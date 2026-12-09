"""Creating the database connection (engine) and sessions."""

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker


def _set_sqlite_pragmas(dbapi_connection, connection_record) -> None:
    """Runs every time a new connection to the SQLite file is opened."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")  # readers and a writer can work at the same time
    cursor.execute("PRAGMA foreign_keys=ON")  # SQLite ignores links between tables unless asked
    cursor.execute("PRAGMA busy_timeout=5000")  # wait up to 5 seconds if the database is busy
    cursor.close()


def create_db_engine(database_url: str) -> Engine:
    """Create the engine (the connection to the database).

    check_same_thread=False: the web server and the background worker run in
    different threads, and SQLite normally refuses to be shared between threads.
    """
    engine = create_engine(database_url, connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _set_sqlite_pragmas)
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a factory that gives out sessions.

    expire_on_commit=False keeps objects usable after commit(). Otherwise SQLAlchemy
    would reload them from the database the next time you touch an attribute.
    """
    return sessionmaker(bind=engine, expire_on_commit=False)
