"""Rank the services of an incident by how well the evidence says "it started here".

Pure functions: the evidence JSON of an incident goes in, ranked candidates come out.
Three signals, each turned into a number between 0 and 1, are combined with fixed weights.
Raw counts are never added together, because they mean different things.
"""

from datetime import datetime
from typing import Any, NamedTuple

# How much each signal counts. They add up to 1 when all signals are available.
SIGNAL_WEIGHTS = {"trace_first": 0.5, "earliest_onset": 0.3, "detector_flagged": 0.2}

# A service whose first new error cluster starts this many seconds after the earliest one
# gets an onset value of 0.5. An untuned starting value.
ONSET_SCALE_SECONDS = 10.0


class Signal(NamedTuple):
    """One piece of evidence for a service, as a number between 0 and 1."""

    name: str
    value: float
    weight: float  # the weights of the available signals add up to 1
    detail: str  # a plain sentence that says why

    @property
    def contribution(self) -> float:
        return self.value * self.weight


class Candidate(NamedTuple):
    service: str
    score: float  # the sum of the contributions of its signals
    signals: list[Signal]


def onset_value(lag_seconds: float) -> float:
    """1 for the earliest start, 0.5 for a start ONSET_SCALE_SECONDS later, and so on down."""
    return 1.0 / (1.0 + max(lag_seconds, 0.0) / ONSET_SCALE_SECONDS)


def trace_counts(evidence: dict[str, Any]) -> tuple[int, dict[str, int]]:
    """The number of failing traces, and how often each service was the first to show a problem."""
    traces = evidence.get("traces") or {}
    first = {row["service"]: row["traces"] for row in traces.get("first_service", [])}
    return traces.get("traces_with_problems", 0), first


def has_trace_evidence(evidence: dict[str, Any]) -> bool:
    return trace_counts(evidence)[0] > 0


def onset_times(evidence: dict[str, Any], incident_start: datetime) -> dict[str, datetime]:
    """When each service's first new error cluster started.

    A cluster that already existed before the incident started is background, not a cause,
    so it does not count.
    """
    onsets: dict[str, datetime] = {}
    for cluster in evidence.get("clusters", []):
        for item in cluster.get("services", []):
            first_seen = datetime.fromisoformat(item["first_seen"])
            if first_seen < incident_start:
                continue
            service = item["service"]
            if service not in onsets or first_seen < onsets[service]:
                onsets[service] = first_seen
    return onsets


def rank_candidates(evidence: dict[str, Any], incident_start: datetime) -> list[Candidate]:
    """Score every service of the incident. The best supported service comes first."""
    rows = {row["service"]: row for row in evidence.get("services", [])}
    if not rows:
        return []
    total_traces, first_counts = trace_counts(evidence)
    onsets = onset_times(evidence, incident_start)

    # Signals that cannot be computed are left out, and the others share their weight.
    names = []
    if total_traces > 0:
        names.append("trace_first")
    if onsets:
        names.append("earliest_onset")
    names.append("detector_flagged")
    total_weight = sum(SIGNAL_WEIGHTS[name] for name in names)
    weights = {name: SIGNAL_WEIGHTS[name] / total_weight for name in names}
    earliest = min(onsets.values()) if onsets else None

    candidates = []
    for service, row in rows.items():
        signals = []
        if "trace_first" in weights:
            count = first_counts.get(service, 0)
            signals.append(
                Signal(
                    "trace_first",
                    count / total_traces,
                    weights["trace_first"],
                    f"{count} of {total_traces} failing requests showed their first problem "
                    "in this service",
                )
            )
        if "earliest_onset" in weights:
            if service in onsets:
                lag = (onsets[service] - earliest).total_seconds()
                value = onset_value(lag)
                started = f"its first new error cluster started at {onsets[service]:%H:%M:%S}"
                if lag < 0.5:
                    # It rounds to 0 s, so say it plainly instead of "0 s after the earliest one".
                    detail = f"{started}, the earliest start in this incident"
                else:
                    detail = f"{started}, {lag:.0f} s after the earliest one"
            else:
                value = 0.0
                detail = "no new error cluster started in this service during the incident"
            signals.append(Signal("earliest_onset", value, weights["earliest_onset"], detail))
        anomalies = row.get("anomalies", 0)
        noun = "anomaly" if anomalies == 1 else "anomalies"
        signals.append(
            Signal(
                "detector_flagged",
                1.0 if anomalies > 0 else 0.0,
                weights["detector_flagged"],
                f"{anomalies} {noun} in this service"
                if anomalies
                else "no anomaly in this service",
            )
        )
        score = sum(signal.contribution for signal in signals)
        candidates.append(Candidate(service, round(score, 4), signals))

    candidates.sort(key=lambda candidate: (-candidate.score, candidate.service))
    return candidates


def confidence_of(ranked: list[Candidate], has_traces: bool) -> str:
    """How clearly the evidence separates the best candidate from the second best.

    This is not a probability. It says how much the evidence leaves no doubt about the order.
    """
    if not ranked:
        return "low"
    top = ranked[0].score
    gap = top - ranked[1].score if len(ranked) > 1 else top
    if top >= 0.7 and gap >= 0.2 and has_traces:
        return "high"
    if top >= 0.5 and gap >= 0.1:
        return "medium"
    return "low"


def describe(candidate: Candidate, rank: int) -> str:
    """A plain sentence for a hypothesis, built from the signals that support it."""
    if rank == 1:
        lead = f"{candidate.service} is the most likely origin of the incident"
    else:
        lead = f"{candidate.service} may have contributed to the incident"
    reasons = [signal.detail for signal in candidate.signals if signal.value > 0]
    if reasons:
        return f"{lead}: " + "; ".join(reasons) + "."
    return f"{lead}: the only evidence is that it logged problems during the incident."
