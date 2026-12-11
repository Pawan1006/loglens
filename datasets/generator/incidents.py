"""Describes an incident (a problem) that we inject into the generated logs.

The Incident object has two jobs:
  1. While generating logs, it tells the traffic simulator when things go wrong.
  2. Afterwards, it becomes the "answer key" entry in the labels file.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

# The scenarios we can generate. We will add more over time.
SCENARIOS = [
    "normal_baseline",
    "db_timeout",
    "bad_deploy",
    "pipeline_normal",
    "storage_outage",
    "memory_leak",
]

# Which fictional system each scenario belongs to:
#   "shop"     = an e-commerce web shop, logs written as JSON Lines
#   "pipeline" = a batch data pipeline, logs written as plain text
SCENARIO_SYSTEMS = {
    "normal_baseline": "shop",
    "db_timeout": "shop",
    "bad_deploy": "shop",
    "pipeline_normal": "pipeline",
    "storage_outage": "pipeline",
    "memory_leak": "shop",
}


@dataclass
class Incident:
    """One problem that happens during a time window."""

    name: str
    description: str
    root_cause_service: str  # the service (or logger) where the problem really started
    root_cause_pattern: str  # text found in the root cause's error messages
    affected_services: list[str]  # every service that shows symptoms
    start: datetime
    end: datetime
    failure_chance: float  # chance that a risky step (query, upload, order) fails

    def is_active(self, moment: datetime) -> bool:
        """Is the incident happening at this moment?"""
        return self.start <= moment < self.end

    def progress(self, moment: datetime) -> float:
        """How far into the incident we are: 0.0 at its start, 1.0 at its end.

        Used by problems that grow slowly, like a memory leak. Outside the incident the
        value is cut to 0.0 or 1.0.
        """
        total = (self.end - self.start).total_seconds()
        elapsed = (moment - self.start).total_seconds()
        return min(1.0, max(0.0, elapsed / total))


def incident_window(start: datetime, duration_minutes: int) -> tuple[datetime, datetime]:
    """Choose when the incident happens.

    It begins halfway through the dataset and lasts 20% of it (but never less than 2 minutes).
    """
    incident_start = start + timedelta(minutes=duration_minutes * 0.5)
    incident_length = timedelta(minutes=max(2, duration_minutes * 0.2))
    return incident_start, incident_start + incident_length


def leak_window(start: datetime, duration_minutes: int) -> tuple[datetime, datetime]:
    """Choose when a memory leak happens. A leak needs time to grow.

    It begins 30% into the dataset and lasts half of it (but never less than 2 minutes).
    """
    incident_start = start + timedelta(minutes=duration_minutes * 0.3)
    incident_length = timedelta(minutes=max(2, duration_minutes * 0.5))
    return incident_start, incident_start + incident_length


def build_incident(scenario: str, start: datetime, duration_minutes: int) -> Incident | None:
    """Create the incident for a scenario. Returns None when nothing should go wrong."""
    if scenario in ("normal_baseline", "pipeline_normal"):
        return None

    if scenario == "db_timeout":
        incident_start, incident_end = incident_window(start, duration_minutes)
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
            end=incident_end,
            failure_chance=0.7,
        )

    if scenario == "bad_deploy":
        incident_start, incident_end = incident_window(start, duration_minutes)
        return Incident(
            name="bad_deploy",
            description="A faulty release (version 2.4.1) of orders-api fails some orders "
            "until it is rolled back",
            root_cause_service="orders-api",
            root_cause_pattern="Unexpected null value",
            affected_services=[
                "orders-api",
                "api-gateway",
                "inventory",  # failed orders never reach these three,
                "postgres-proxy",  # so their volume drops a little
                "payments",
            ],
            start=incident_start,
            end=incident_end,
            failure_chance=0.35,
        )

    if scenario == "storage_outage":
        incident_start, incident_end = incident_window(start, duration_minutes)
        return Incident(
            name="storage_outage",
            description="The storage service is unreachable, so batches cannot be saved",
            root_cause_service="storage.Client",
            root_cause_pattern="Upload failed after",
            affected_services=["storage.Client", "ingest.Writer", "scheduler.Scheduler"],
            start=incident_start,
            end=incident_end,
            failure_chance=0.7,
        )

    if scenario == "memory_leak":
        incident_start, incident_end = leak_window(start, duration_minutes)
        return Incident(
            name="memory_leak",
            description="orders-api slowly runs out of memory: garbage collection pauses get "
            "more frequent until orders crash and the service restarts",
            root_cause_service="orders-api",
            root_cause_pattern="Garbage collection pause",
            affected_services=["orders-api", "api-gateway"],
            start=incident_start,
            end=incident_end,
            failure_chance=0.5,  # chance that an order crashes at the very end of the leak
        )

    raise ValueError(f"Unknown scenario: {scenario}")