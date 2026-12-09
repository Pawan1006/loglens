"""The Anomaly table: an unusual value found by a detector."""

from datetime import datetime

from sqlalchemy import Float, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class Anomaly(Base):
    """For example: 'db' had 40 errors in this minute, but about 2 is normal."""

    __tablename__ = "anomalies"
    __table_args__ = (Index("ix_anomalies_job_id_window_start", "job_id", "window_start"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"))

    service: Mapped[str] = mapped_column(String(100))

    # Which number was unusual, e.g. "error_count".
    metric: Mapped[str] = mapped_column(String(50))

    window_start: Mapped[datetime] = mapped_column(UTCDateTime)
    window_end: Mapped[datetime] = mapped_column(UTCDateTime)

    observed_value: Mapped[float] = mapped_column(Float)  # what we saw
    baseline_value: Mapped[float] = mapped_column(Float)  # what is normal
    score: Mapped[float] = mapped_column(Float)  # how unusual (higher = more unusual)

    # Which method found it, e.g. "robust_zscore" (later also "isolation_forest").
    detector: Mapped[str] = mapped_column(String(50))

    # low, medium or high
    severity: Mapped[str] = mapped_column(String(20), default="medium")
