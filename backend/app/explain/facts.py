"""Facts: turn an incident and its ranked hypotheses into a short numbered list of facts.

The input is plain dictionaries (the shape of the stored evidence), so this can be tested
without a database. Text that comes from log files is cleaned first: it is not trusted.
"""

import re
from typing import Any, NamedTuple

MAX_HYPOTHESES = 3
MAX_SERVICES = 5
MAX_CLUSTERS = 3
MAX_TRACE_SERVICES = 3
MAX_TEXT_CHARS = 160
MAX_NAME_CHARS = 60

CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")
# Runs of '=' or backticks could imitate the markers around the facts block in the prompt.
MARKER_RUNS = re.compile(r"={3,}|`{3,}")


class Fact(NamedTuple):
    id: str  # E1, E2, ...: what the explanation cites
    key: str  # what it is about: "incident", "hyp:1", "svc:orders-api", "cluster:7", "traces"
    text: str  # one line, safe to put in a prompt


def clean(value: object, limit: int = MAX_TEXT_CHARS) -> str:
    """Make text from a log safe for a prompt: one line, no control characters, short."""
    text = CONTROL_CHARACTERS.sub(" ", str(value))
    text = MARKER_RUNS.sub(" ", text).replace('"', "'")
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def ordered_clusters(incident: dict[str, Any]) -> list[dict[str, Any]]:
    """The error groups most tied to the incident first (share, then size in the incident)."""
    clusters = incident.get("clusters") or []
    ranked = sorted(
        clusters,
        key=lambda item: (-float(item.get("share", 0)), -int(item.get("entries_in_window", 0))),
    )
    return ranked[:MAX_CLUSTERS]


def hypothesis_text(hypothesis: dict[str, Any]) -> str:
    signals = "; ".join(
        f"{clean(signal['signal'], 30)}={float(signal['value']):.2f}"
        for signal in hypothesis.get("signals") or []
    )
    service = clean(hypothesis["service"], MAX_NAME_CHARS)
    confidence = clean(hypothesis["confidence"], 10)
    text = (
        f"Hypothesis #{hypothesis['rank']}: {service}, "
        f"score {float(hypothesis['score']):.2f}, confidence {confidence}."
    )
    return f"{text} Signals: {signals}." if signals else text


def service_text(item: dict[str, Any]) -> str:
    text = (
        f"Service {clean(item['service'], MAX_NAME_CHARS)}: {item.get('anomalies', 0)} anomalies, "
        f"{item.get('problem_entries', 0)} problem log entries"
    )
    if item.get("first_problem"):
        text += f", first problem at {clean(item['first_problem'], 30)}"
    return text + "."


def cluster_text(cluster: dict[str, Any]) -> str:
    return (
        f"Error group of {cluster.get('size', 0)} log entries, "
        f"{cluster.get('entries_in_window', 0)} of them in this incident "
        f"({float(cluster.get('share', 0)):.0%} of its problem entries): "
        f"'{clean(cluster.get('text', ''))}'"
    )


def trace_item(traces: dict[str, Any]) -> tuple[str, str]:
    count = traces.get("traces_with_problems") or 0
    if not count:
        message = (
            "No traces with problems were found, so how the problem spread "
            "between services could not be followed."
        )
        return "no_traces", message
    firsts = traces.get("first_service") or []
    parts = ", ".join(
        f"{clean(item['service'], MAX_NAME_CHARS)} ({item['traces']} traces)"
        for item in firsts[:MAX_TRACE_SERVICES]
    )
    text = f"{count} traces had problems."
    if parts:
        text += f" The first problem in these traces appeared in: {parts}."
    return "traces", text


def build_facts(incident: dict[str, Any], hypotheses: list[dict[str, Any]]) -> list[Fact]:
    """The numbered facts the explanation is allowed to use."""
    services = incident.get("services") or []
    incident_text = (
        f"Incident from {incident['start']} to {incident['end']} UTC, "
        f"severity {clean(incident['severity'], 20)}, {len(services)} services involved."
    )
    items: list[tuple[str, str]] = [("incident", incident_text)]
    items += [
        (f"hyp:{item['rank']}", hypothesis_text(item)) for item in hypotheses[:MAX_HYPOTHESES]
    ]
    items += [(f"svc:{item['service']}", service_text(item)) for item in services[:MAX_SERVICES]]
    items += [
        (f"cluster:{item['cluster_id']}", cluster_text(item)) for item in ordered_clusters(incident)
    ]
    items.append(trace_item(incident.get("traces") or {}))
    return [Fact(f"E{number}", key, text) for number, (key, text) in enumerate(items, start=1)]
