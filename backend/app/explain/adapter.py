"""Turn stored incidents and hypotheses into the plain dicts the explanation code takes.

The functions only read attributes (start_time, evidence, ...), so they work with database rows
and with simple test objects alike. This module never touches the database itself.
"""

from datetime import UTC, datetime
from typing import Any, Protocol

# The explanation text shows times to the minute, in UTC.
TIME_FORMAT = "%Y-%m-%d %H:%M"


class StoredIncident(Protocol):
    """The attributes of an Incident row that we read."""

    severity: str
    start_time: datetime
    end_time: datetime
    evidence: dict[str, Any] | None


class StoredHypothesis(Protocol):
    """The attributes of a Hypothesis row that we read."""

    rank: int
    root_cause_service: str
    score: float
    confidence: str
    evidence: list[dict[str, Any]] | None


def format_time(value: datetime) -> str:
    """A time as 'YYYY-MM-DD HH:MM' in UTC. A time without a zone is taken to be UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).strftime(TIME_FORMAT)


def incident_input(incident: StoredIncident) -> dict[str, Any]:
    """The incident as the dict that explain_incident takes."""
    evidence = incident.evidence or {}
    return {
        "start": format_time(incident.start_time),
        "end": format_time(incident.end_time),
        "severity": incident.severity,
        "services": evidence.get("services") or [],
        "clusters": evidence.get("clusters") or [],
        "traces": evidence.get("traces") or {},
    }


def hypotheses_input(hypotheses: list[StoredHypothesis]) -> list[dict[str, Any]]:
    """The hypotheses as dicts, best first (by rank)."""
    ordered = sorted(hypotheses, key=lambda hypothesis: hypothesis.rank)
    return [
        {
            "rank": hypothesis.rank,
            "service": hypothesis.root_cause_service,
            "score": hypothesis.score,
            "confidence": hypothesis.confidence,
            "signals": hypothesis.evidence or [],
        }
        for hypothesis in ordered
    ]
