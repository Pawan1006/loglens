"""The IncidentAnomaly table: which anomalies belong to which incident."""

from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class IncidentAnomaly(Base):
    """A link table. The pair (incident, anomaly) is the key, so a link is stored only once."""

    __tablename__ = "incident_anomalies"
    __table_args__ = (Index("ix_incident_anomalies_anomaly_id", "anomaly_id"),)

    incident_id: Mapped[int] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), primary_key=True
    )
    anomaly_id: Mapped[int] = mapped_column(
        ForeignKey("anomalies.id", ondelete="CASCADE"), primary_key=True
    )
