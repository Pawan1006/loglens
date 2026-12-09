"""The ClusterTemplate table: which templates belong to which cluster."""

from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ClusterTemplate(Base):
    """A link table. It has no id of its own: the pair (cluster, template) is the key."""

    __tablename__ = "cluster_templates"
    __table_args__ = (Index("ix_cluster_templates_template_id", "template_id"),)

    cluster_id: Mapped[int] = mapped_column(
        ForeignKey("error_clusters.id", ondelete="CASCADE"), primary_key=True
    )
    template_id: Mapped[int] = mapped_column(
        ForeignKey("log_templates.id", ondelete="CASCADE"), primary_key=True
    )
