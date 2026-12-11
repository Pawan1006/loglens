"""Evaluation helpers: judge one pipeline result against its answer key and count the results.

Pure functions, no database. The script scripts/evaluate.py runs the pipeline and uses these.
"""

from datetime import datetime
from typing import Any, NamedTuple

CONFIDENCE_ORDER = ["high", "medium", "low", "none"]


class FoundIncident(NamedTuple):
    """An incident the pipeline found, reduced to what the evaluation needs."""

    start: datetime
    end: datetime
    ranking: list[str]  # the services of its hypotheses, best first
    confidence: str | None  # confidence of the best hypothesis (None if there is none)


class Outcome(NamedTuple):
    """The result for one log, compared with its answer key."""

    name: str
    scenario: str
    has_incident: bool  # the answer key has an incident
    status: str  # how the job ended
    incidents: int  # incidents found
    detected: bool  # one of them overlaps the key's window
    false_incidents: int  # incidents that overlap nothing in the key
    fragments: int  # extra incidents that also overlap the key's window
    rank: int | None  # rank of the true root-cause service in the judged incident
    confidence: str | None  # confidence of that incident's best hypothesis


def overlap_seconds(
    start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime
) -> float:
    """How long two time ranges overlap (0 if they do not)."""
    latest_start = max(start_a, start_b)
    earliest_end = min(end_a, end_b)
    return max((earliest_end - latest_start).total_seconds(), 0.0)


def judge(
    name: str,
    scenario: str,
    key: dict[str, Any] | None,
    status: str,
    found: list[FoundIncident],
) -> Outcome:
    """Compare the incidents found in one log with its answer key (None for a healthy log)."""
    has_incident = key is not None
    if status != "completed":
        return Outcome(name, scenario, has_incident, status, 0, False, 0, 0, None, None)
    if key is None:
        return Outcome(name, scenario, False, status, len(found), False, len(found), 0, None, None)

    key_start = datetime.fromisoformat(key["start"])
    key_end = datetime.fromisoformat(key["end"])
    matched = [
        (seconds, incident)
        for incident in found
        if (seconds := overlap_seconds(incident.start, incident.end, key_start, key_end)) > 0
    ]
    false_incidents = len(found) - len(matched)
    if not matched:
        return Outcome(
            name, scenario, True, status, len(found), False, false_incidents, 0, None, None
        )

    best = max(matched, key=lambda item: item[0])[1]  # the largest overlap
    root = key["root_cause_service"]
    rank = best.ranking.index(root) + 1 if root in best.ranking else None
    return Outcome(
        name, scenario, True, status, len(found), True,
        false_incidents, len(matched) - 1, rank, best.confidence,
    )  # fmt: skip


def tally(outcomes: list[Outcome]) -> dict[str, int]:
    """Count the measures over a list of outcomes."""
    return {
        "logs": len(outcomes),
        "errors": sum(outcome.status != "completed" for outcome in outcomes),
        "detected": sum(outcome.detected for outcome in outcomes),
        "top1": sum(outcome.rank == 1 for outcome in outcomes),
        "top3": sum(outcome.rank is not None and outcome.rank <= 3 for outcome in outcomes),
        "logs_with_incidents": sum(outcome.incidents > 0 for outcome in outcomes),
        "false_incidents": sum(outcome.false_incidents for outcome in outcomes),
        "fragments": sum(outcome.fragments for outcome in outcomes),
    }


def group_tally(outcomes: list[Outcome]) -> dict[str, dict[str, int]]:
    """A tally per scenario, plus one for all of them under the name 'all'."""
    groups: dict[str, list[Outcome]] = {}
    for outcome in sorted(outcomes, key=lambda item: item.scenario):
        groups.setdefault(outcome.scenario, []).append(outcome)
    result = {scenario: tally(items) for scenario, items in groups.items()}
    result["all"] = tally(outcomes)
    return result


def confidence_table(incident_logs: list[Outcome]) -> dict[str, dict[str, int]]:
    """For each confidence level: how many incidents were found, and how often rank 1 was right."""
    table = {}
    for level in CONFIDENCE_ORDER:
        items = [o for o in incident_logs if o.detected and (o.confidence or "none") == level]
        if items:
            table[level] = {"logs": len(items), "right": sum(o.rank == 1 for o in items)}
    return table


def summarize(outcomes: list[Outcome]) -> dict[str, Any]:
    incident_logs = [outcome for outcome in outcomes if outcome.has_incident]
    healthy_logs = [outcome for outcome in outcomes if not outcome.has_incident]
    return {
        "incident_logs": group_tally(incident_logs),
        "healthy_logs": group_tally(healthy_logs),
        "confidence": confidence_table(incident_logs),
    }


def problems(outcomes: list[Outcome]) -> list[tuple[str, str]]:
    """Everything that did not go perfectly, as (log name, what happened)."""
    found = []
    for outcome in outcomes:
        name = outcome.name
        if outcome.status != "completed":
            found.append((name, f"the job ended with status {outcome.status}"))
            continue
        if not outcome.has_incident:
            if outcome.incidents:
                found.append(
                    (name, f"false alarm: {outcome.incidents} incident(s) on a healthy log")
                )
            continue
        if not outcome.detected:
            found.append((name, "missed: no incident overlaps the answer key's window"))
        elif outcome.rank is None:
            found.append(
                (name, "incident found, but the true root cause service is not in the ranking")
            )
        elif outcome.rank > 1:
            found.append(
                (name, f"true root cause ranked #{outcome.rank} (confidence {outcome.confidence})")
            )
        if outcome.false_incidents:
            found.append(
                (
                    name,
                    f"{outcome.false_incidents} extra incident(s) outside the answer key's window",
                )
            )
        if outcome.fragments:
            found.append((name, f"the incident was split into {outcome.fragments + 1} pieces"))
    return found


def ratio(part: int, whole: int) -> str:
    return f"{part}/{whole}"


def format_report(outcomes: list[Outcome], split: str) -> str:
    """The results as text tables. Counts, not percentages: the logs are few."""
    summary = summarize(outcomes)
    lines = [f"Split: {split}, datasets: {len(outcomes)}", ""]

    lines.append("Incident logs (the answer key has an incident)")
    lines.append(
        f"{'scenario':<18}{'logs':>5}{'detected':>10}{'top-1':>8}{'top-3':>8}"
        f"{'false':>7}{'split':>7}"
    )
    for scenario, count in summary["incident_logs"].items():
        logs = count["logs"]
        lines.append(
            f"{scenario:<18}{logs:>5}{ratio(count['detected'], logs):>10}"
            f"{ratio(count['top1'], logs):>8}{ratio(count['top3'], logs):>8}"
            f"{count['false_incidents']:>7}{count['fragments']:>7}"
        )
    lines.append("  false = incidents outside the answer key's window, split = extra pieces")
    lines.append("")

    lines.append("Healthy logs (the answer key has no incident)")
    lines.append(f"{'scenario':<18}{'logs':>5}{'with incident':>15}{'false incidents':>17}")
    for scenario, count in summary["healthy_logs"].items():
        logs = count["logs"]
        lines.append(
            f"{scenario:<18}{logs:>5}{ratio(count['logs_with_incidents'], logs):>15}"
            f"{count['false_incidents']:>17}"
        )
    lines.append("")

    lines.append("Confidence of the best hypothesis (incident logs where an incident was found)")
    lines.append(f"{'confidence':<12}{'logs':>5}{'rank 1 right':>14}")
    for level, count in summary["confidence"].items():
        lines.append(f"{level:<12}{count['logs']:>5}{ratio(count['right'], count['logs']):>14}")
    lines.append("")

    errors = summary["incident_logs"]["all"]["errors"] + summary["healthy_logs"]["all"]["errors"]
    lines.append(f"Jobs that did not complete: {errors}")
    found = problems(outcomes)
    lines.append("Not perfect:" if found else "Nothing went wrong.")
    lines.extend(f"  {name}: {text}" for name, text in found)
    return "\n".join(lines)


def ensure_split_allowed(split: str, confirmed: bool, already_run: bool) -> None:
    """The test split is for the final result only, and it may be run once."""
    if split not in ("dev", "test"):
        raise ValueError(f"Unknown split '{split}'.")
    if split == "dev":
        return
    if not confirmed:
        raise ValueError(
            "The test split is for the final result only. "
            "Add --confirm-final to confirm that you want to run it now."
        )
    if already_run:
        raise ValueError(
            "The test split was already used. Its results are in the record file, "
            "and it must not be run again after changes."
        )
