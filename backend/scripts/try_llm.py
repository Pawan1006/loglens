"""Try the real Ollama model on one made-up incident (no database needed).

Run from the backend folder, with Ollama running and the model pulled:

    python -m scripts.try_llm

It prints the prompt, the model's raw answer for each attempt, and the final result.
Nothing is stored.
"""

import json
from typing import Any

from app.explain.deterministic import explain_without_llm
from app.explain.facts import build_facts
from app.explain.generate import explain_incident, statements_for
from app.explain.ollama_client import OllamaClient
from app.explain.prompt import build_prompt

# The shape of the real bad_deploy_dev_2 incident. The signal values are made up.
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
    {"rank": 1, "service": "orders-api", "score": 0.94, "confidence": "high", "signals": [
        {"signal": "trace_first", "value": 0.88, "weight": 0.5, "contribution": 0.44, "detail": ""},
        {"signal": "earliest_onset", "value": 1.0, "weight": 0.3, "contribution": 0.3, "detail": ""},
        {"signal": "detector_flagged", "value": 1.0, "weight": 0.2, "contribution": 0.2, "detail": ""},
    ]},
    {"rank": 2, "service": "api-gateway", "score": 0.5, "confidence": "low", "signals": [
        {"signal": "earliest_onset", "value": 0.99, "weight": 0.3, "contribution": 0.297, "detail": ""},
        {"signal": "detector_flagged", "value": 1.0, "weight": 0.2, "contribution": 0.2, "detail": ""},
    ]},
    {"rank": 3, "service": "payments", "score": 0.04, "confidence": "low", "signals": []},
]  # fmt: skip


class ShowingClient:
    """Wraps the real client and prints each raw answer, to see why an answer is rejected."""

    def __init__(self, inner: OllamaClient) -> None:
        self.inner = inner
        self.model = inner.model

    def complete(self, system: str, user: str, schema: dict[str, Any]) -> str:
        print(f"--- asking {self.model} (this can take tens of seconds) ...", flush=True)
        answer = self.inner.complete(system, user, schema)
        print("--- raw answer:")
        print(answer)
        return answer


def main() -> None:
    rules = explain_without_llm(INCIDENT, HYPOTHESES, build_facts(INCIDENT, HYPOTHESES))
    system, user = build_prompt(statements_for(rules))
    print("=== PROMPT (user part) ===")
    print(user)
    print(f"(system {len(system)} characters, user {len(user)} characters)\n")

    result = explain_incident(INCIDENT, HYPOTHESES, ShowingClient(OllamaClient()))

    print("\n=== RESULT ===")
    print(f"source:   {result.source}")
    print(f"model:    {result.model}")
    print(f"attempts: {result.attempts}")
    print(f"seconds:  {result.seconds:.1f}")
    print(f"problem:  {result.problem}")
    print(f"prompt hash: {(result.prompt_hash or '')[:16]}")
    print(f"narrative: {result.narrative}")
    print("\n=== RULE-BASED EXPLANATION (always present) ===")
    print(json.dumps(result.explanation.model_dump(), indent=2))


if __name__ == "__main__":
    main()
