"""Check the model's paragraph. It is untrusted until it passes every test here."""

import re

from pydantic import ValidationError

from app.explain.schema import Narrative

NUMBER = re.compile(r"\d+(?:\.\d+)?")
WORD = re.compile(r"[a-z]+")

# Words that make a claim a statement may not support. The first trial wrote "the most problem
# log entries" about a service that had fewer. A word is allowed only if a statement uses it too.
# This is a heuristic: it catches this kind of overreach, not every wrong sentence.
CLAIM_WORDS = frozenset(
    {
        "most", "least", "only", "all", "every", "largest", "biggest", "highest", "lowest",
        "never", "always", "first", "earliest", "entirely", "completely",
    }
)  # fmt: skip


class InvalidExplanation(Exception):
    """The answer is not acceptable. The message says why (it is sent back on a retry)."""


def allowed_numbers(texts: list[str]) -> set[float]:
    """The numbers in the texts. A share like 0.88 also allows 88 (as in '88%')."""
    allowed = set()
    for text in texts:
        for token in NUMBER.findall(text):
            value = float(token)
            allowed.add(round(value, 4))
            if "." in token and 0 <= value <= 1:
                allowed.add(round(value * 100, 4))
    return allowed


def check_narrative(raw: str, statements: list[str], top_service: str, services: list[str]) -> str:
    """The paragraph if the answer passes every check, otherwise InvalidExplanation."""
    try:
        narrative = Narrative.model_validate_json(raw).narrative.strip()
    except ValidationError as error:
        raise InvalidExplanation("The answer does not match the schema.") from error

    text = narrative.lower()
    source = "\n".join(statements).lower()
    if top_service.lower() not in text:
        raise InvalidExplanation(f"The paragraph must name the top service, {top_service}.")

    for service in services:
        if service.lower() in text and service.lower() not in source:
            raise InvalidExplanation(
                f"The paragraph mentions {service}, which no statement mentions."
            )

    allowed = allowed_numbers(statements)
    for token in NUMBER.findall(narrative):
        if "." not in token and len(token) < 2:
            continue  # single digits are too common in ordinary words to check
        if round(float(token), 4) not in allowed:
            raise InvalidExplanation(f"The number {token} is not in the evidence.")

    unsupported = sorted((set(WORD.findall(text)) & CLAIM_WORDS) - set(WORD.findall(source)))
    if unsupported:
        raise InvalidExplanation(f"The paragraph says '{unsupported[0]}', which no statement says.")
    return narrative
