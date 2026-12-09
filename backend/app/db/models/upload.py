"""The uploads table: one row per uploaded log file."""

from datetime import UTC, datetime

from sqlalchemy import BigInteger, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class Upload(Base):
    """One uploaded log file."""

    __tablename__ = "uploads"

    id: Mapped[int] = mapped_column(primary_key=True)

    # The name the user gave the file, and where we saved our copy.
    filename: Mapped[str] = mapped_column(String(255))
    stored_path: Mapped[str] = mapped_column(String(500))

    # Size in bytes, and a fingerprint of the content (SHA-256, 64 hex characters).
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))

    # jsonl, json, csv or text. Empty until the parser detects it.
    format: Mapped[str | None] = mapped_column(String(20), default=None)

    # Timezone to assume for timestamps that have none (such as our pipeline logs).
    source_timezone: Mapped[str] = mapped_column(String(64), default="UTC")

    # Where the file is in its life: "stored" for now. More statuses come later.
    status: Mapped[str] = mapped_column(String(20), default="stored")

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
