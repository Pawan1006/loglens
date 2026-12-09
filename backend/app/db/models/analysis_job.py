"""The AnalysisJob table: one run of the analysis pipeline on an upload."""

from datetime import UTC, datetime

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class AnalysisJob(Base):
    """A background job. The worker picks up jobs whose status is 'queued'."""

    __tablename__ = "analysis_jobs"
    __table_args__ = (
        Index("ix_analysis_jobs_upload_id", "upload_id"),
        Index("ix_analysis_jobs_status", "status"),  # the worker searches by status
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # If the upload is deleted, its jobs are deleted too.
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id", ondelete="CASCADE"))

    # queued -> running -> completed (or failed)
    status: Mapped[str] = mapped_column(String(20), default="queued")

    # Which pipeline step is running now, e.g. "parsing" (empty until the job starts).
    stage: Mapped[str | None] = mapped_column(String(50), nullable=True)

    # 0 to 100, shown as a progress bar in the dashboard.
    progress: Mapped[int] = mapped_column(Integer, default=0)

    # Filled only when the job fails. A readable message, never a raw traceback.
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # The settings used for this run (window size, thresholds, ...), so results can be reproduced.
    parameters: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
