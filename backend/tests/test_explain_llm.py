"""Tests for checking the model's paragraph and for the fallback (a fake client, no Ollama)."""

import json
from typing import Any

import pytest

from app.explain import generate
from app.explain.deterministic import explain_without_llm
from app.explain.facts import build_facts
from app.explain.generate import explain_incident, statements_for
from app.explain.ollama_client import LlmError
from app.explain.validate import InvalidExplanation, check_narrative

# A small made-up incident, in the shape of the stored evidence.
INCIDENT = {
    "start": "2026-03-01 10:15",
    "end": "2026-03-01 10:21",
    "severity": "medium",
    "services": [
        {"service": "orders-api", "anomalies": 4, "problem_entries": 30},
        {"service": "api-gateway", "anomalies": 4, "problem_entries": 33},
    ],
    "clusters": [],
    "traces": {},
}
HYPOTHESES = [
    {"rank": 1, "service": "orders-api", "score": 0.94, "confidence": "high", "signals": [
        {"signal": "trace_first", "value": 0.88, "weight": 0.5, "contribution": 0.44, "detail": ""},
        {"signal": "earliest_onset", "value": 1.0, "weight": 0.3, "contribution": 0.3, "detail": ""},
        {"signal": "detector_flagged", "value": 1.0, "weight": 0.2, "contribution": 0.2, "detail": ""},
    ]},
    {"rank": 2, "service": "api-gateway", "score": 0.5, "confidence": "low", "signals": []},
]  # fmt: skip

RULES = explain_without_llm(INCIDENT, HYPOTHESES, build_facts(INCIDENT, HYPOTHESES))
STATEMENTS = statements_for(RULES)
SERVICES = ["api-gateway", "orders-api"]

GOOD = (
    "LogLens found an incident between 10:15 and 10:21 UTC. The most likely root cause is "
    "orders-api, as a ranked hypothesis, not proof. In 88% of the failing traces the first "
    "problem appeared in orders-api, and the anomaly detector flagged it."
)


def answer(text: str) -> str:
    return json.dumps({"narrative": text})


class FakeClient:
    """Answers from a list (an Exception in the list is raised) and remembers what it was asked."""

    def __init__(self, answers: list[str | Exception]) -> None:
        self.model = "fake-model"
        self.answers = list(answers)
        self.users: list[str] = []

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        self.users.append(user)
        reply = self.answers.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


# ---- checking the paragraph ----


def test_a_good_paragraph_is_accepted() -> None:
    assert check_narrative(answer(GOOD), STATEMENTS, "orders-api", SERVICES) == GOOD


def test_text_that_is_not_json_is_rejected() -> None:
    with pytest.raises(InvalidExplanation, match="schema"):
        check_narrative("orders-api is the cause.", STATEMENTS, "orders-api", SERVICES)


def test_a_paragraph_that_does_not_name_the_top_service_is_rejected() -> None:
    text = "The incident was serious and several things went wrong at the same time."

    with pytest.raises(InvalidExplanation, match="top service"):
        check_narrative(answer(text), STATEMENTS, "orders-api", SERVICES)


def test_a_number_that_is_not_in_the_statements_is_rejected() -> None:
    text = "The service orders-api is the likely cause, and it wrote 777 errors in the window."

    with pytest.raises(InvalidExplanation, match="777"):
        check_narrative(answer(text), STATEMENTS, "orders-api", SERVICES)


def test_a_claim_word_that_no_statement_uses_is_rejected() -> None:
    text = "The service orders-api is the likely cause because it had the largest number of errors."

    with pytest.raises(InvalidExplanation, match="largest"):
        check_narrative(answer(text), STATEMENTS, "orders-api", SERVICES)


def test_a_service_that_no_statement_mentions_is_rejected() -> None:
    text = "The service orders-api is the likely cause, and api-gateway was affected as well."

    with pytest.raises(InvalidExplanation, match="api-gateway"):
        check_narrative(answer(text), STATEMENTS, "orders-api", SERVICES)


# ---- the fallback ----


def test_without_a_client_only_the_rule_based_explanation_is_used() -> None:
    result = explain_incident(INCIDENT, HYPOTHESES)

    assert result.source == "rules"
    assert result.narrative is None
    assert result.model is None
    assert result.attempts == 0
    assert result.problem is None
    assert result.explanation == RULES


def test_a_valid_paragraph_is_used_next_to_the_rule_based_explanation() -> None:
    client = FakeClient([answer(GOOD)])

    result = explain_incident(INCIDENT, HYPOTHESES, client)

    assert result.source == "llm"
    assert result.narrative == GOOD
    assert result.model == "fake-model"
    assert result.attempts == 1
    assert result.problem is None
    assert len(result.prompt_hash or "") == 64
    assert result.explanation == RULES  # the evidence is never replaced


def test_the_prompt_text_is_not_kept_in_the_result() -> None:
    result = explain_incident(INCIDENT, HYPOTHESES, FakeClient([answer(GOOD)]))

    assert "VERIFIED STATEMENTS" not in repr(result)


def test_an_invalid_paragraph_is_retried_once_with_the_reason() -> None:
    bad = answer(
        "The service orders-api is the likely cause, and it wrote 777 errors in the window."
    )
    client = FakeClient([bad, answer(GOOD)])

    result = explain_incident(INCIDENT, HYPOTHESES, client)

    assert result.source == "llm"
    assert result.attempts == 2
    assert "rejected" in client.users[1]
    assert "777" in client.users[1]


def test_two_invalid_paragraphs_fall_back_to_the_rules() -> None:
    bad = answer("The incident was serious and several things went wrong at the same time.")
    client = FakeClient([bad, bad])

    result = explain_incident(INCIDENT, HYPOTHESES, client)

    assert result.source == "rules"
    assert result.narrative is None
    assert result.attempts == 2
    assert (result.problem or "").startswith("The model's answer was rejected")
    assert result.explanation == RULES


def test_an_unreachable_server_falls_back_without_a_retry() -> None:
    client = FakeClient([LlmError("Ollama could not be reached, or took too long.")])

    result = explain_incident(INCIDENT, HYPOTHESES, client)

    assert result.source == "rules"
    assert result.attempts == 1
    assert "could not be reached" in (result.problem or "")
    assert len(client.users) == 1


def test_a_prompt_that_is_too_long_falls_back_without_asking_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def too_long(statements: Any) -> tuple[str, str]:
        raise ValueError("The prompt is too long.")

    monkeypatch.setattr(generate, "build_prompt", too_long)
    client = FakeClient([answer(GOOD)])

    result = explain_incident(INCIDENT, HYPOTHESES, client)

    assert result.source == "rules"
    assert "too long" in (result.problem or "")
    assert client.users == []


def test_without_hypotheses_the_model_is_never_asked() -> None:
    client = FakeClient([answer(GOOD)])

    result = explain_incident(INCIDENT, [], client)

    assert result.source == "rules"
    assert client.users == []
