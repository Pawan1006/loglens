"""Build the evidence of one incident from numbers (pure functions, no database).

The evidence is stored as JSON in incidents.evidence and used by the ranking in M10.
"""

from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any, NamedTuple

from app.correlation.grouping import AnomalyPoint

# An incident is looked at from this many windows before its start to this many after its end.
CLUSTER_MARGIN_WINDOWS = 1

# A cluster belongs to an incident when at least this share of its warning/error entries
# lies inside that range. An untuned starting value.
MIN_CLUSTER_SHARE = 0.5


class ProblemCount(NamedTuple):
    """Warning/error entries of one service inside the range."""

    service: str
    entries: int
    first_seen: datetime


class ClusterCount(NamedTuple):
    """Warning/error entries of one cluster, from one service, inside the range."""

    cluster_id: int
    service: str
    entries: int
    first_seen: datetime


class ClusterInfo(NamedTuple):
    cluster_id: int
    text: str
    size: int  # all warning/error entries of the cluster, inside the range or not


class Evidence(NamedTuple):
    data: dict[str, Any]  # what is stored as JSON
    cluster_ids: list[int]  # the clusters that belong to the incident


def iso_utc(moment: datetime) -> str:
    """A UTC time as text, for JSON: 2026-03-01T10:05:00.000Z. A time without zone is UTC."""
    aware = moment if moment.tzinfo else moment.replace(tzinfo=UTC)
    return aware.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def share_of(entries_in_range: int, size: int) -> float:
    return entries_in_range / size if size else 0.0


def service_rows(anomalies: list[AnomalyPoint], problems: list[ProblemCount]) -> list[dict]:
    """One row per service that has an anomaly or problem entries, earliest trouble first."""
    first_anomaly: dict[str, datetime] = {}
    anomaly_counts: Counter[str] = Counter()
    for anomaly in anomalies:
        anomaly_counts[anomaly.service] += 1
        first_anomaly[anomaly.service] = min(
            first_anomaly.get(anomaly.service, anomaly.start), anomaly.start
        )
    problem_of = {problem.service: problem for problem in problems}

    def earliest(name: str) -> tuple[datetime, str]:
        times = [first_anomaly[name]] if name in first_anomaly else []
        if name in problem_of:
            times.append(problem_of[name].first_seen)
        return min(times), name

    rows = []
    for name in sorted(set(first_anomaly) | set(problem_of), key=earliest):
        problem = problem_of.get(name)
        rows.append(
            {
                "service": name,
                "first_anomaly": iso_utc(first_anomaly[name]) if name in first_anomaly else None,
                "anomalies": anomaly_counts[name],
                "first_problem": iso_utc(problem.first_seen) if problem else None,
                "problem_entries": problem.entries if problem else 0,
            }
        )
    return rows


def build_evidence(
    anomalies: list[AnomalyPoint],
    problems: list[ProblemCount],
    cluster_counts: list[ClusterCount],
    cluster_infos: list[ClusterInfo],
    low: datetime,
    high: datetime,
    settings: dict[str, Any],
    min_share: float = MIN_CLUSTER_SHARE,
) -> Evidence:
    """Collect the evidence of one incident and decide which clusters belong to it."""
    counts_of: dict[int, list[ClusterCount]] = defaultdict(list)
    for count in cluster_counts:
        counts_of[count.cluster_id].append(count)

    cluster_rows = []
    cluster_ids = []
    for info in sorted(cluster_infos, key=lambda item: item.cluster_id):
        counts = sorted(counts_of.get(info.cluster_id, []), key=lambda c: (c.first_seen, c.service))
        inside = sum(count.entries for count in counts)
        share = share_of(inside, info.size)
        if inside == 0 or share < min_share:
            continue
        cluster_ids.append(info.cluster_id)
        cluster_rows.append(
            {
                "cluster_id": info.cluster_id,
                "text": info.text,
                "size": info.size,
                "entries_in_window": inside,
                "share": round(share, 3),
                "first_seen": iso_utc(counts[0].first_seen),
                "services": [
                    {
                        "service": count.service,
                        "entries": count.entries,
                        "first_seen": iso_utc(count.first_seen),
                    }
                    for count in counts
                ],
            }
        )

    data = {
        "settings": settings,
        "window": {"start": iso_utc(low), "end": iso_utc(high)},
        "services": service_rows(anomalies, problems),
        "clusters": cluster_rows,
    }
    return Evidence(data, cluster_ids)
