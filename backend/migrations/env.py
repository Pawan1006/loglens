"""Alembic environment: tells Alembic which database to use and what our models look like."""

from logging.config import fileConfig

from alembic import context

from app.core.config import get_settings
from app.db import models  # noqa: F401  (registers all tables with Base)
from app.db.base import Base
from app.db.session import create_db_engine
from app.db.types import UTCDateTime

config = context.config

# Set up logging from alembic.ini. Tests turn this off, because it would
# change the logging of the whole test run.
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def render_item(type_, obj, autogen_context):
    """Control how autogenerate writes certain things into migration files.

    Our UTCDateTime column is a plain DATETIME in the database. We write it as
    sa.DateTime() so that migration files never depend on our application code
    (the application code will change over time, old migrations must not).
    """
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    return False  # False means: use the normal rendering


def run_migrations() -> None:
    """Connect to the database and run the migrations."""
    if context.is_offline_mode():
        raise RuntimeError("Offline mode (generating SQL text) is not supported in LogLens.")

    # Use the address given by the caller (tests do this), or fall back to our settings.
    url = config.get_main_option("sqlalchemy.url")
    if not url:
        settings = get_settings()
        settings.data_dir.mkdir(parents=True, exist_ok=True)  # SQLite needs the folder to exist
        url = settings.sqlalchemy_url

    engine = create_db_engine(url)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,  # what the models look like
            render_item=render_item,
            render_as_batch=True,  # lets future migrations alter SQLite tables
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run_migrations()
