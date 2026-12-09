"""The LlmExplanation table: optional text written by a local LLM about an incident."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.db.types import UTCDateTime


class LlmExplanation(Base):
    """LogLens works without an LLM, so many incidents will have no row here."""

    __tablename__ = "llm_explanations"
    __table_args__ = (Index("ix_llm_explanations_incident_id", "incident_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    incident_id: Mapped[int] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))

    # Which model wrote it, e.g. "llama3.2".
    model: Mapped[str] = mapped_column(String(100))

    # A fingerprint of the input we sent. We do not keep the prompt itself (it holds log text).
    prompt_hash: Mapped[str] = mapped_column(String(64))

    # ok = LLM answer accepted, fallback = we used a template text instead, failed = no answer.
    status: Mapped[str] = mapped_column(String(20), default="ok")

    # True only if our checks confirmed the text uses facts from the evidence and nothing else.
    grounded: Mapped[bool] = mapped_column(Boolean, default=False)

    explanation: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=lambda: datetime.now(UTC))
