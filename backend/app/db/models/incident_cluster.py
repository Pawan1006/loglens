"""The IncidentCluster table: which error clusters belong to which incident."""

from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class IncidentCluster(Base):
    """A link table. The pair (incident, cluster) is the key."""

    __tablename__ = "incident_clusters"
    __table_args__ = (Index("ix_incident_clusters_cluster_id", "cluster_id"),)

    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True
    )
    cluster_id: Mapped[int] = mapped_column(
        ForeignKey("error_clusters.id", ondelete="CASCADE"), primary_key=True
    )
