"""The explanation without an LLM: plain rules over the same evidence.

This is the baseline. It is always available, and the LLM text is only a bonus on top of it.
"""

from typing import Any

from app.explain.facts import Fact, clean, ordered_clusters
from app.explain.schema import Explanation, Reason

# If the top two scores are closer than this, the evidence does not separate them clearly.
CLOSE_SCORE_GAP = 0.2


def fact_id(facts: list[Fact], key: str) -> str | None:
    return next((fact.id for fact in facts if fact.key == key), None)


def signal_sentence(signal: dict[str, Any]) -> str | None:
    """A signal in plain words (None for a signal that says nothing useful)."""
    name = signal["signal"]
    value = float(signal["value"])
    if name == "trace_first":
        return f"In {value:.0%} of the failing traces, the first problem appeared in this service."
    if name == "earliest_onset":
        if value >= 0.5:
            return "It was among the first services to show trouble."
        return "It showed trouble later than the earliest service."
    if name == "detector_flagged" and value >= 0.5:
        return "The anomaly detector flagged this service in the incident window."
    return None


def reasons_for(incident: dict[str, Any], top: dict[str, Any], facts: list[Fact]) -> list[Reason]:
    reasons = []
    hypothesis_fact = fact_id(facts, f"hyp:{top['rank']}")
    by_weight = sorted(
        top.get("signals") or [], key=lambda item: -float(item.get("contribution", 0))
    )
    for signal in by_weight:
        sentence = signal_sentence(signal)
        if sentence and hypothesis_fact and len(reasons) < 3:
            reasons.append(Reason(text=sentence, evidence=[hypothesis_fact]))

    service_fact = fact_id(facts, f"svc:{top['service']}")
    item = next((s for s in incident.get("services") or [] if s["service"] == top["service"]), None)
    if item and service_fact and (item.get("anomalies") or item.get("problem_entries")):
        text = (
            f"It had {item.get('anomalies', 0)} anomalies and "
            f"{item.get('problem_entries', 0)} problem log entries in the incident."
        )
        reasons.append(Reason(text=text, evidence=[service_fact]))

    clusters = ordered_clusters(incident)
    cluster_fact = fact_id(facts, f"cluster:{clusters[0]['cluster_id']}") if clusters else None
    if cluster_fact:
        text = f"The error group most concentrated in this incident was '{clean(clusters[0]['text'])}'."
        reasons.append(Reason(text=text, evidence=[cluster_fact]))
    return reasons


def checks_for(incident: dict[str, Any], hypotheses: list[dict[str, Any]]) -> list[str]:
    """Things an engineer can look at next. They come from the evidence, not from guesses."""
    top = hypotheses[0]
    service = top["service"]
    signals = {item["signal"]: float(item["value"]) for item in top.get("signals") or []}
    checks = []
    if signals.get("trace_first", 0) > 0:
        checks.append(
            f"Open the failing traces whose first problem was in {service} "
            "and read the first error message."
        )
    clusters = ordered_clusters(incident)
    if clusters:
        text = clean(clusters[0]["text"], 80)
        checks.append(
            f"Search the logs of {service} for the error group '{text}' and check when it first appeared."
        )
    if signals.get("earliest_onset", 0) >= 0.5:
        checks.append(
            f"Check what changed in {service} shortly before {incident['start']} UTC, "
            "such as deploys, configuration or dependencies."
        )
    if (
        len(hypotheses) > 1
        and float(top["score"]) - float(hypotheses[1]["score"]) < CLOSE_SCORE_GAP
    ):
        second = hypotheses[1]["service"]
        checks.append(
            f"Compare {service} with {second}, because the evidence does not separate them clearly."
        )
    if not checks:
        checks.append(f"Read the logs of {service} around the incident window.")
    return checks[:5]


def caveats_for(top: dict[str, Any], facts: list[Fact]) -> list[str]:
    caveats = ["This is a ranked hypothesis from the evidence, not a proven cause."]
    if top["confidence"] == "low":
        caveats.append(
            "Confidence is low: the evidence does not clearly separate the top service from the others."
        )
    if fact_id(facts, "no_traces"):
        caveats.append(
            "No traces with problems were found, so how the problem spread between services was not checked."
        )
    return caveats


def explain_without_llm(
    incident: dict[str, Any], hypotheses: list[dict[str, Any]], facts: list[Fact]
) -> Explanation:
    """The rule-based explanation of an incident."""
    start, end = incident["start"], incident["end"]
    if not hypotheses:
        return Explanation(
            summary=f"LogLens found an incident from {start} to {end} UTC, but no ranked hypotheses.",
            top_service="",
            reasons=[],
            next_checks=["Read the logs of the affected services around the incident window."],
            caveats=["No root-cause hypotheses were produced for this incident."],
        )
    top = hypotheses[0]
    summary = (
        f"LogLens found an incident from {start} to {end} UTC (severity {incident['severity']}). "
        f"The most likely root cause is {top['service']} ({top['confidence']} confidence)."
    )
    return Explanation(
        summary=summary,
        top_service=top["service"],
        reasons=reasons_for(incident, top, facts),
        next_checks=checks_for(incident, hypotheses),
        caveats=caveats_for(top, facts),
    )
