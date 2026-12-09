"""The base class that every database model (table) inherits from."""

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# Rules for naming constraints (primary keys, foreign keys, ...).
# Without them the database invents random names, and migrations that later
# change a table (especially in SQLite) become hard to write.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Every table model in LogLens is a subclass of this class."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)
