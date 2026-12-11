"""The shapes used for explanations.

Explanation is what the rule-based code writes (reasons, checks and caveats, with fact ids).
Narrative is all the LLM writes: one short paragraph. Length limits stop essays.
"""

from typing import Annotated, Any

from pydantic import BaseModel, Field


class Reason(BaseModel):
    """One reason, with the ids of the facts (E1, E2, ...) it relies on."""

    text: Annotated[str, Field(max_length=300)]
    evidence: list[Annotated[str, Field(max_length=10)]] = Field(max_length=6)


class Explanation(BaseModel):
    summary: str = Field(max_length=600)
    top_service: str = Field(max_length=80)
    reasons: list[Reason] = Field(max_length=5)
    next_checks: list[Annotated[str, Field(max_length=250)]] = Field(max_length=5)
    caveats: list[Annotated[str, Field(max_length=250)]] = Field(max_length=4)


class Narrative(BaseModel):
    """What the LLM writes: one short paragraph in plain English, nothing else."""

    narrative: str = Field(min_length=40, max_length=600)


def narrative_schema() -> dict[str, Any]:
    """The JSON schema sent to Ollama, so it can only answer in this shape."""
    return Narrative.model_json_schema()
