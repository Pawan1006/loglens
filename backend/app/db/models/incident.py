"""The Incident table: a group of related problems that happened together."""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class Incident(Base):
    """For example: 'db had an error spike, then gateway timeouts', 12:03 to 12:08."""

    __tablename__ = "incidents"
    __table_args__ = (Index("ix_incidents_job_id", "job_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("analysis_jobs.id", ondelete="CASCADE"))

    title: Mapped[str] = mapped_column(String(200))

    # low, medium or high
    severity: Mapped[str] = mapped_column(String(20), default="medium")

    start_time: Mapped[datetime] = mapped_column(UTCDateTime)
    end_time: Mapped[datetime] = mapped_column(UTCDateTime)

    # A list of service names, e.g. ["db", "gateway"].
    affected_services: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # What supports the incident: who showed trouble first, which clusters, trace order.
    # Filled in M9, used by the root cause ranking in M10.
    evidence: Mapped[dict | None] = mapped_column(JSON, nullable=True)
