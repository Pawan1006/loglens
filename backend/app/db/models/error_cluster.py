"""The ErrorCluster table: a group of similar error messages."""

from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class ErrorCluster(Base):
    """Many different message templates can mean the same problem. A cluster groups them."""

    __tablename__ = "error_clusters"
    __table_args__ = (Index("ix_error_clusters_job_id", "job_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"))

    # Which clustering method made this group, e.g. "agglomerative".
    algorithm: Mapped[str] = mapped_column(String(30))

    # One template that stands for the whole group (shown in the dashboard).
    representative_text: Mapped[str] = mapped_column(Text)

    # Total log entries in the group.
    size: Mapped[int] = mapped_column(Integer, default=0)

    first_seen: Mapped[datetime] = mapped_column(UTCDateTime)
    last_seen: Mapped[datetime] = mapped_column(UTCDateTime)
