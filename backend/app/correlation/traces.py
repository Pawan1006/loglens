"""Summarize how failures travelled between services inside requests (pure functions).

A trace is one request that passes through several services; all its log lines share a trace
id. If the first warning or error of a trace comes from service A and later ones from B and
C, the failure was seen in A first. That is evidence, not proof: it depends on the clocks.
"""

from collections import Counter, defaultdict
from datetime import datetime
from itertools import pairwise
from typing import Any, NamedTuple

MAX_HOPS = 10  # how many service-to-service steps are kept in the summary


class TraceEntry(NamedTuple):
    """A warning or error entry that belongs to a trace."""

    trace_id: str
    service: str
    timestamp: datetime
    order: int  # breaks ties between entries with the same time (the entry id)


def summarize_traces(
    entries: list[TraceEntry], truncated: bool = False, max_hops: int = MAX_HOPS
) -> dict[str, Any]:
    """Count, over all traces, which service showed a problem first and how it moved on."""
    by_trace: dict[str, list[TraceEntry]] = defaultdict(list)
    for entry in entries:
        by_trace[entry.trace_id].append(entry)

    first_counts: Counter[str] = Counter()
    hop_counts: Counter[tuple[str, str]] = Counter()
    across_services = 0
    for items in by_trace.values():
        items.sort(key=lambda item: (item.timestamp, item.order))
        first_counts[items[0].service] += 1
        # Services in the order of their first problem entry, each once.
        services = list(dict.fromkeys(item.service for item in items))
        if len(services) > 1:
            across_services += 1
        for source, target in pairwise(services):
            hop_counts[(source, target)] += 1

    first_service = [
        {"service": service, "traces": count}
        for service, count in sorted(first_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    hops = [
        {"from": source, "to": target, "traces": count}
        for (source, target), count in sorted(
            hop_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ][:max_hops]
    return {
        "traces_with_problems": len(by_trace),
        "traces_across_services": across_services,
        "first_service": first_service,
        "hops": hops,
        "truncated": truncated,
    }
