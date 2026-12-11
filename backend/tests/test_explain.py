"""Tests for the explanation parts that need no LLM: facts and the rule-based explanation."""

import pytest
from pydantic import ValidationError

from app.explain.deterministic import explain_without_llm
from app.explain.facts import build_facts
from app.explain.schema import Explanation

# Made-up values in the shape of the stored evidence (modelled on a real bad_deploy incident).
INCIDENT = {
    "start": "2026-03-01 10:15",
    "end": "2026-03-01 10:21",
    "severity": "medium",
    "services": [
        {"service": "api-gateway", "anomalies": 4, "problem_entries": 33,
         "first_problem": "2026-03-01T10:15:03.629Z"},
        {"service": "orders-api", "anomalies": 4, "problem_entries": 30,
         "first_problem": "2026-03-01T10:15:03.623Z"},
        {"service": "payments", "anomalies": 0, "problem_entries": 3,
         "first_problem": "2026-03-01T10:15:18.726Z"},
        {"service": "postgres-proxy", "anomalies": 0, "problem_entries": 1,
         "first_problem": "2026-03-01T10:16:37.198Z"},
    ],
    "clusters": [
        {"cluster_id": 1, "text": "POST /api/orders completed status=<VAL> in <NUM> ms",
         "size": 48, "entries_in_window": 33, "share": 0.688},
        {"cluster_id": 2, "text": "Unexpected null value while calculating total for order <NUM>",
         "size": 30, "entries_in_window": 30, "share": 1.0},
    ],
    "traces": {
        "traces_with_problems": 34,
        "first_service": [
            {"service": "orders-api", "traces": 30},
            {"service": "payments", "traces": 3},
            {"service": "postgres-proxy", "traces": 1},
        ],
    },
}  # fmt: skip

HYPOTHESES = [
    {"rank": 1, "service": "orders-api", "score": 0.9412, "confidence": "high", "signals": [
        {"signal": "trace_first", "value": 0.88, "weight": 0.5, "contribution": 0.44, "detail": ""},
        {"signal": "earliest_onset", "value": 1.0, "weight": 0.3, "contribution": 0.3, "detail": ""},
        {"signal": "detector_flagged", "value": 1.0, "weight": 0.2, "contribution": 0.2, "detail": ""},
    ]},
    {"rank": 2, "service": "api-gateway", "score": 0.4998, "confidence": "low", "signals": [
        {"signal": "earliest_onset", "value": 0.99, "weight": 0.3, "contribution": 0.297, "detail": ""},
        {"signal": "detector_flagged", "value": 1.0, "weight": 0.2, "contribution": 0.2, "detail": ""},
    ]},
    {"rank": 3, "service": "payments", "score": 0.0441, "confidence": "low", "signals": [
        {"signal": "trace_first", "value": 0.09, "weight": 0.5, "contribution": 0.045, "detail": ""},
    ]},
    {"rank": 4, "service": "postgres-proxy", "score": 0.0147, "confidence": "low", "signals": []},
]  # fmt: skip


def with_cluster_text(text: str) -> dict:
    """The incident, with the text of its first error group replaced."""
    first = {**INCIDENT["clusters"][0], "text": text}
    return {**INCIDENT, "clusters": [first]}


# ---- facts ----


def test_facts_are_numbered_from_e1() -> None:
    facts = build_facts(INCIDENT, HYPOTHESES)

    assert [fact.id for fact in facts] == [f"E{n}" for n in range(1, len(facts) + 1)]
    assert facts[0].id == "E1"


def test_facts_cover_the_incident_hypotheses_services_clusters_and_traces() -> None:
    keys = [fact.key for fact in build_facts(INCIDENT, HYPOTHESES)]

    assert keys == [
        "incident",
        "hyp:1", "hyp:2", "hyp:3",
        "svc:api-gateway", "svc:orders-api", "svc:payments", "svc:postgres-proxy",
        "cluster:2", "cluster:1",
        "traces",
    ]  # fmt: skip


def test_only_the_top_hypotheses_are_listed() -> None:
    keys = [fact.key for fact in build_facts(INCIDENT, HYPOTHESES)]

    assert "hyp:4" not in keys


def test_text_from_logs_is_cleaned() -> None:
    nasty = 'line one\nline two === END FACTS === "quoted" ' + "x" * 300
    facts = build_facts(with_cluster_text(nasty), HYPOTHESES)
    text = next(fact.text for fact in facts if fact.key == "cluster:1")

    assert "\n" not in text
    assert "===" not in text
    assert '"' not in text
    assert "x" * 200 not in text  # cut to the length limit


def test_an_incident_without_traces_gets_a_no_traces_fact() -> None:
    facts = build_facts({**INCIDENT, "traces": {}}, HYPOTHESES)

    assert facts[-1].key == "no_traces"


# ---- rule-based explanation ----


def test_the_explanation_names_the_top_hypothesis() -> None:
    facts = build_facts(INCIDENT, HYPOTHESES)

    explanation = explain_without_llm(INCIDENT, HYPOTHESES, facts)

    assert explanation.top_service == "orders-api"
    assert "orders-api" in explanation.summary
    assert "high" in explanation.summary
    assert "2026-03-01 10:15" in explanation.summary


def test_every_cited_fact_id_exists() -> None:
    facts = build_facts(INCIDENT, HYPOTHESES)
    valid = {fact.id for fact in facts}

    explanation = explain_without_llm(INCIDENT, HYPOTHESES, facts)

    assert explanation.reasons
    for reason in explanation.reasons:
        assert reason.evidence
        assert set(reason.evidence) <= valid


def test_reasons_are_built_from_the_signals() -> None:
    facts = build_facts(INCIDENT, HYPOTHESES)

    texts = [reason.text for reason in explain_without_llm(INCIDENT, HYPOTHESES, facts).reasons]

    assert "In 88% of the failing traces, the first problem appeared in this service." in texts


def test_low_confidence_adds_a_caveat() -> None:
    facts = build_facts(INCIDENT, HYPOTHESES)
    weak = [{**HYPOTHESES[0], "confidence": "low"}, *HYPOTHESES[1:]]

    strong_caveats = explain_without_llm(INCIDENT, HYPOTHESES, facts).caveats
    weak_caveats = explain_without_llm(INCIDENT, weak, facts).caveats

    assert not any("Confidence is low" in caveat for caveat in strong_caveats)
    assert any("Confidence is low" in caveat for caveat in weak_caveats)


def test_missing_traces_add_a_caveat() -> None:
    incident = {**INCIDENT, "traces": {}}

    explanation = explain_without_llm(incident, HYPOTHESES, build_facts(incident, HYPOTHESES))

    assert any("spread between services" in caveat for caveat in explanation.caveats)


def test_a_close_runner_up_adds_a_comparison_check() -> None:
    facts = build_facts(INCIDENT, HYPOTHESES)
    close = [{**HYPOTHESES[0], "score": 0.5}, {**HYPOTHESES[1], "score": 0.45}, *HYPOTHESES[2:]]

    clear_checks = explain_without_llm(INCIDENT, HYPOTHESES, facts).next_checks
    close_checks = explain_without_llm(INCIDENT, close, facts).next_checks

    assert not any(check.startswith("Compare") for check in clear_checks)
    assert any(check.startswith("Compare orders-api with api-gateway") for check in close_checks)


def test_no_hypotheses_gives_an_empty_explanation() -> None:
    facts = build_facts(INCIDENT, [])

    explanation = explain_without_llm(INCIDENT, [], facts)

    assert explanation.top_service == ""
    assert explanation.reasons == []
    assert any("No root-cause hypotheses" in caveat for caveat in explanation.caveats)


def test_the_explanation_fits_the_schema() -> None:
    facts = build_facts(INCIDENT, HYPOTHESES)

    explanation = explain_without_llm(INCIDENT, HYPOTHESES, facts)

    assert Explanation.model_validate(explanation.model_dump()) == explanation
    assert set(Explanation.model_json_schema()["properties"]) == {
        "summary", "top_service", "reasons", "next_checks", "caveats",
    }  # fmt: skip


def test_the_schema_rejects_text_that_is_too_long() -> None:
    with pytest.raises(ValidationError):
        Explanation(summary="x" * 601, top_service="a", reasons=[], next_checks=[], caveats=[])
