"""The LogTemplate table: a message pattern with the variable parts masked."""

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LogTemplate(Base):
    """For example 'Timeout after <NUM> ms' stands for thousands of similar messages."""

    __tablename__ = "log_templates"
    __table_args__ = (
        # Within one upload, each pattern is stored only once.
        UniqueConstraint(
            "upload_id",
            "template_hash",
            name="uq_log_templates_upload_id_template_hash",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id", ondelete="CASCADE"))

    # A short fingerprint of the template text, used to find it quickly.
    template_hash: Mapped[str] = mapped_column(String(64))
    template_text: Mapped[str] = mapped_column(Text)

    # How many log entries use this template.
    occurrences: Mapped[int] = mapped_column(Integer, default=0)
