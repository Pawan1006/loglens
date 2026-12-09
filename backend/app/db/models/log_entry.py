"""The LogEntry table: one parsed, normalized, redacted log line."""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class LogEntry(Base):
    """Every log format (text, JSON, CSV) ends up as rows of this one shape."""

    __tablename__ = "log_entries"
    __table_args__ = (
        # Most queries ask: "entries of this upload in this time range".
        Index("ix_log_entries_upload_id_timestamp", "upload_id", "timestamp"),
        # Following one request across services.
        Index("ix_log_entries_upload_id_trace_id", "upload_id", "trace_id"),
        Index("ix_log_entries_template_id", "template_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id", ondelete="CASCADE"))

    # Position in the original file. Keeps the original order when timestamps are equal.
    line_number: Mapped[int] = mapped_column(Integer)

    # Always UTC. Lines without a usable timestamp go to parse_errors instead.
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime)

    # DEBUG, INFO, WARNING, ERROR, CRITICAL, or UNKNOWN when the log has no level.
    level: Mapped[str] = mapped_column(String(10), default="UNKNOWN")

    # Which service wrote it. "unknown" when the log has no such field.
    service: Mapped[str] = mapped_column(String(100), default="unknown")

    # The message text AFTER redaction (secrets removed).
    message: Mapped[str] = mapped_column(Text)

    # Set after template extraction. If the template is deleted, this becomes empty.
    template_id: Mapped[int | None] = mapped_column(
        ForeignKey("log_templates.id", ondelete="SET NULL"), nullable=True
    )

    # Only present in logs that carry a request/trace identifier.
    trace_id: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # Any other fields from the original line (HTTP status, latency, ...).
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)
