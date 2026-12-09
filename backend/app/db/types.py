"""Custom column types."""

from datetime import UTC, datetime

from sqlalchemy import DateTime
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class UTCDateTime(TypeDecorator):
    """A datetime column that always stores and returns timezone-aware UTC datetimes.

    Why we need it: SQLite has no real datetime type and forgets timezones.
    This type fixes that with two simple rules:
      - Saving:  refuse datetimes without a timezone, and convert the rest to UTC.
      - Loading: attach the UTC timezone again.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Runs when saving to the database."""
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Datetime has no timezone. Attach one before saving it.")
        # Store the time as UTC (without the timezone label, which SQLite cannot keep).
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Runs when loading from the database."""
        if value is None:
            return None
        # Everything we stored is UTC, so we put the label back.
        return value.replace(tzinfo=UTC)
