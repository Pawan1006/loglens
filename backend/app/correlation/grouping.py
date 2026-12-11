"""Group anomalies that happened close together (pure functions, no database)."""

from datetime import datetime, timedelta
from typing import NamedTuple

SEVERITY_ORDER = {"low": 0, "medium": 1, "high": 2}
MAX_SHOWN_SERVICES = 3
MAX_TITLE_LENGTH = 200  # the size of the title column


class AnomalyPoint(NamedTuple):
    """The parts of an anomaly that grouping needs."""

    id: int
    service: str
    start: datetime
    end: datetime
    severity: str


def group_anomalies(points: list[AnomalyPoint], max_gap: timedelta) -> list[list[AnomalyPoint]]:
    """Split anomalies into groups of anomalies that are close together in time.

    An anomaly joins the current group when it starts at most `max_gap` after the latest end
    in the group. The groups come in time order, and so do the anomalies inside each group.
    """
    if max_gap < timedelta(0):
        raise ValueError("max_gap must not be negative.")

    groups: list[list[AnomalyPoint]] = []
    group_end: datetime | None = None
    for point in sorted(points, key=lambda p: (p.start, p.end, p.id)):
        if group_end is not None and point.start - group_end <= max_gap:
            groups[-1].append(point)
            group_end = max(group_end, point.end)  # an early long window must not shrink it
        else:
            groups.append([point])
            group_end = point.end
    return groups


def services_in_order(points: list[AnomalyPoint]) -> list[str]:
    """Service names, each once, in the order they first appear."""
    return list(dict.fromkeys(point.service for point in points))


def highest_severity(points: list[AnomalyPoint]) -> str:
    """The most serious severity in the group. Unknown values count as low."""
    best = "low"
    for point in points:
        if SEVERITY_ORDER.get(point.severity, 0) > SEVERITY_ORDER[best]:
            best = point.severity
    return best


def make_title(services: list[str], start: datetime, end: datetime) -> str:
    """A short description such as 'Anomalies in db, api (2026-03-01 10:05 to ... UTC)'."""
    shown = ", ".join(services[:MAX_SHOWN_SERVICES])
    hidden = len(services) - MAX_SHOWN_SERVICES
    if hidden > 0:
        shown += f" and {hidden} more"
    title = f"Anomalies in {shown} ({start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC)"
    return title[:MAX_TITLE_LENGTH]
