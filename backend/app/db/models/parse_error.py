"""The ParseError table: lines we could not understand."""

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ParseError(Base):
    """We keep bad lines instead of crashing or silently dropping them."""

    __tablename__ = "parse_errors"
    __table_args__ = (Index("ix_parse_errors_upload_id", "upload_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id", ondelete="CASCADE"))
    line_number: Mapped[int] = mapped_column(Integer)

    # Why it failed, e.g. "no timestamp found".
    reason: Mapped[str] = mapped_column(String(200))

    # The start of the bad line, cut to 500 characters and redacted before saving.
    raw_sample: Mapped[str] = mapped_column(String(500))
