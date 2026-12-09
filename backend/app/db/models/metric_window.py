"""The MetricWindow table: counts for one service in one time window."""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class MetricWindow(Base):
    """For example: service 'db', 12:03:00 to 12:04:00, 40 entries, 7 errors."""

    __tablename__ = "metric_windows"
    __table_args__ = (
        # One row per service per window per job. This also makes lookups by job fast.
        UniqueConstraint(
            "job_id",
            "service",
            "window_start",
            name="uq_metric_windows_job_id_service_window_start",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # If the job is deleted, its windows are deleted too.
    job_id: Mapped[int] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"))

    service: Mapped[str] = mapped_column(String(100))
    window_start: Mapped[datetime] = mapped_column(UTCDateTime)
    window_seconds: Mapped[int] = mapped_column(Integer)

    entry_count: Mapped[int] = mapped_column(Integer, default=0)
    error_count: Mapped[int] = mapped_column(Integer, default=0)  # ERROR and CRITICAL
    warning_count: Mapped[int] = mapped_column(Integer, default=0)

    # Templates seen for the first time in this window (new kinds of messages).
    new_template_count: Mapped[int] = mapped_column(Integer, default=0)

    # Room for more numbers later (latency, unique traces, ...) without changing the table.
    features: Mapped[dict | None] = mapped_column(JSON, nullable=True)
