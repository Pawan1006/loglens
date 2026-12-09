"""The Hypothesis table: one ranked guess about what caused an incident."""

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Hypothesis(Base):
    """LogLens cannot prove a cause from logs, so every result is a ranked hypothesis."""

    __tablename__ = "hypotheses"
    __table_args__ = (
        # Within one incident every rank (1, 2, 3, ...) is used once.
        UniqueConstraint("incident_id", "rank", name="uq_hypotheses_incident_id_rank"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))

    # 1 is the most likely guess.
    rank: Mapped[int] = mapped_column(Integer)

    # The service we suspect, and a plain-language description of the guess.
    root_cause_service: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text)

    # Evidence-based score (higher = better supported).
    score: Mapped[float] = mapped_column(Float)

    # low, medium or high. Starts as "low" until the evidence says otherwise.
    confidence: Mapped[str] = mapped_column(String(20), default="low")

    # The signals behind the score, e.g. [{"signal": "first_anomaly", "weight": 0.5}].
    evidence: Mapped[list | None] = mapped_column(JSON, nullable=True)
