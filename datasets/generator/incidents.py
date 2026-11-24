"""Describes an incident (a problem) that we inject into the generated logs.

The Incident object has two jobs:
  1. While generating logs, it tells the traffic simulator when things go wrong.
  2. Afterwards, it becomes the "answer key" entry in the labels file.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

# The scenarios we can generate. We will add more over time.
SCENARIOS = ["normal_baseline", "db_timeout"]


@dataclass
class Incident:
    """One problem that happens during a time window."""

    name: str
    description: str
    root_cause_service: str  # the service where the problem really started
    root_cause_pattern: str  # text found in the root cause's error messages
    affected_services: list[str]  # every service that shows symptoms
    start: datetime
    end: datetime
    failure_chance: float  # chance that a database query fails during the incident

    def is_active(self, moment: datetime) -> bool:
        """Is the incident happening at this moment?"""
        return self.start <= moment < self.end


def build_incident(scenario: str, start: datetime, duration_minutes: int) -> Incident | None:
    """Create the incident for a scenario. Returns None when nothing should go wrong."""
    if scenario == "normal_baseline":
        return None

    if scenario == "db_timeout":
        # The incident begins halfway through the dataset and lasts 20% of it
        # (but never less than 2 minutes).
        incident_start = start + timedelta(minutes=duration_minutes * 0.5)
        incident_length = timedelta(minutes=max(2, duration_minutes * 0.2))
        return Incident(
            name="db_timeout",
            description="Database connection timeouts cause failed orders",
            root_cause_service="postgres-proxy",
            root_cause_pattern="Connection timeout after",
            affected_services=[
                "postgres-proxy",
                "inventory",
                "orders-api",
                "api-gateway",
                "payments",  # payments are not reached when orders fail, so volume drops
            ],
            start=incident_start,
            end=incident_start + incident_length,
            failure_chance=0.7,
        )

    raise ValueError(f"Unknown scenario: {scenario}")
