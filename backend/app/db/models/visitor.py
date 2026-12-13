"""The visitors table: one row per anonymous browser session."""

from datetime import UTC, datetime

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class Visitor(Base):
    """An anonymous visitor. The browser holds a secret in a cookie; we keep only its hash."""

    __tablename__ = "visitors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # SHA-256 of the secret in the cookie (64 hex characters). The secret itself is never stored.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))

    # Refreshed at most once an hour, so a busy browser does not write to the database all day.
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
