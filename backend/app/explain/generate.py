"""Explain an incident: rule-based evidence always, plus an LLM paragraph if it passes checks."""

import time
from dataclasses import dataclass
from typing import Any, Protocol

from app.explain.deterministic import explain_without_llm
from app.explain.facts import build_facts
from app.explain.ollama_client import LlmError
from app.explain.prompt import build_prompt, prompt_hash
from app.explain.schema import Explanation, narrative_schema
from app.explain.validate import InvalidExplanation, check_narrative


class LlmClient(Protocol):
    """What the explanation code needs from an LLM client (a fake one is used in tests)."""

    model: str

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str: ...


@dataclass(frozen=True)
class ExplanationResult:
    explanation: Explanation  # always the rule-based one: this is the evidence
    narrative: str | None  # the checked LLM paragraph (None if there is none)
    source: str  # "llm" if there is a narrative, otherwise "rules"
    model: str | None  # the model that was asked (None if no LLM was used)
    prompt_hash: str | None  # a hash of the first prompt; the prompt text is never kept
    seconds: float
    attempts: int  # how many times the model was asked
    problem: str | None  # why there is no narrative (None if there is one, or none was asked)


def statements_for(explanation: Explanation) -> list[str]:
    """The verified statements the model may rephrase: the summary and the reasons."""
    top = explanation.top_service
    reasons = [f"About {top}: {reason.text}" for reason in explanation.reasons]
    return [explanation.summary, *reasons]


def explain_incident(
    incident: dict[str, Any],
    hypotheses: list[dict[str, Any]],
    client: LlmClient | None = None,
    retries: int = 1,
) -> ExplanationResult:
    """The explanation of an incident, with an LLM paragraph if a client is given and it behaves."""
    started = time.monotonic()
    facts = build_facts(incident, hypotheses)
    rules = explain_without_llm(incident, hypotheses, facts)

    def result(
        narrative: str | None = None,
        attempts: int = 0,
        problem: str | None = None,
        digest: str | None = None,
    ) -> ExplanationResult:
        source = "llm" if narrative else "rules"
        model = client.model if client is not None and attempts else None
        seconds = time.monotonic() - started
        return ExplanationResult(
            rules, narrative, source, model, digest, seconds, attempts, problem
        )

    if client is None or not hypotheses:
        return result()
    statements = statements_for(rules)
    try:
        system, user = build_prompt(statements)
    except ValueError as error:
        return result(problem=str(error))

    digest = prompt_hash(system, user)
    schema = narrative_schema()
    known = {item["service"] for item in incident.get("services") or []}
    services = sorted(known | {item["service"] for item in hypotheses})
    note = ""
    problem = ""
    for attempt in range(1, retries + 2):
        try:
            raw = client.complete(system, user + note, schema)
        except LlmError as error:
            return result(attempts=attempt, problem=str(error), digest=digest)  # no retry: slow
        try:
            narrative = check_narrative(raw, statements, rules.top_service, services)
        except InvalidExplanation as error:
            problem = str(error)
            note = f"\nYour previous answer was rejected: {problem} Fix it and answer again."
            continue
        return result(narrative, attempt, None, digest)
    rejected = f"The model's answer was rejected: {problem}"
    return result(attempts=retries + 1, problem=rejected, digest=digest)
