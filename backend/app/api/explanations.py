"""Endpoints that explain an incident: rule-based evidence, and an optional AI paragraph.

Only the visitor who owns the analysis can read or request an explanation.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.visitors import current_visitor
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.models import LlmExplanation, Visitor
from app.explain.facts import build_facts
from app.explain.generate import LlmClient, explain_incident
from app.explain.ollama_client import OllamaClient
from app.explain.schema import Explanation
from app.explain.service import latest_attempt, latest_ok, load_inputs, save_attempt
from app.services.ownership import owned_incident

router = APIRouter(prefix="/api/v1", tags=["explanations"])


class IncidentNotFound(AppError):
    status_code = 404
    code = "INCIDENT_NOT_FOUND"
    default_message = "No incident with this id."


class FactOut(BaseModel):
    """One fact the explanation refers to (E1, E2, ...)."""

    id: str
    text: str


class AiParagraph(BaseModel):
    """The paragraph written by the local model. Always labeled as AI-generated."""

    text: str
    model: str
    created_at: datetime
    ai_generated: bool = True
    notice: str


class ExplanationResponse(BaseModel):
    incident_id: int
    rule_based: Explanation  # always present: the evidence is the source of truth
    facts: list[FactOut]  # the facts that the evidence ids (E1, E2, ...) point to
    ai_paragraph: AiParagraph | None  # the newest accepted AI paragraph, if any
    last_attempt_status: str | None  # ok, fallback or failed (None: the model was never asked)
    problem: str | None = None  # why the latest request got no paragraph (POST only)


def get_llm_client() -> LlmClient:
    """The local model client, built from the settings. Tests replace this with a fake."""
    settings = get_settings()
    return OllamaClient(
        base_url=settings.ollama_url,
        model=settings.ollama_model,
        timeout=settings.ollama_timeout_seconds,
    )


def notice_for(model: str) -> str:
    return (
        f"Written by the AI model {model} from the evidence above. "
        "It may be wrong; the evidence is the source of truth."
    )


def paragraph_out(row: LlmExplanation) -> AiParagraph:
    return AiParagraph(
        text=row.explanation,
        model=row.model,
        created_at=row.created_at,
        notice=notice_for(row.model),
    )


def build_response(
    db: Session,
    incident_id: int,
    incident: dict,
    hypotheses: list[dict],
    rules: Explanation,
    problem: str | None = None,
) -> ExplanationResponse:
    facts = build_facts(incident, hypotheses)
    ok_row = latest_ok(db, incident_id)
    last = latest_attempt(db, incident_id)
    return ExplanationResponse(
        incident_id=incident_id,
        rule_based=rules,
        facts=[FactOut(id=fact.id, text=fact.text) for fact in facts],
        ai_paragraph=None if ok_row is None else paragraph_out(ok_row),
        last_attempt_status=None if last is None else last.status,
        problem=problem,
    )


def rule_based_explanation(db: Session, incident_id: int) -> ExplanationResponse:
    """The rule-based explanation of an incident (no ownership check: the caller did it)."""
    inputs = load_inputs(db, incident_id)
    if inputs is None:
        raise IncidentNotFound
    incident, hypotheses = inputs
    result = explain_incident(incident, hypotheses)  # no client: rules only, nothing stored
    return build_response(db, incident_id, incident, hypotheses, result.explanation)


@router.get("/incidents/{incident_id}/explanation", response_model=ExplanationResponse)
def get_explanation(
    incident_id: int,
    db: Annotated[Session, Depends(get_db)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
) -> ExplanationResponse:
    """The rule-based explanation, plus the newest AI paragraph if one was requested before."""
    if owned_incident(db, visitor, incident_id) is None:
        raise IncidentNotFound
    return rule_based_explanation(db, incident_id)


@router.post("/incidents/{incident_id}/explanation", response_model=ExplanationResponse)
def request_ai_paragraph(
    incident_id: int,
    db: Annotated[Session, Depends(get_db)],
    client: Annotated[LlmClient, Depends(get_llm_client)],
    visitor: Annotated[Visitor | None, Depends(current_visitor)],
) -> ExplanationResponse:
    """Ask the local model for a paragraph (slow: tens of seconds) and store the attempt.

    Ownership is checked first, so a stranger can never make the model run.
    """
    if owned_incident(db, visitor, incident_id) is None:
        raise IncidentNotFound
    inputs = load_inputs(db, incident_id)
    if inputs is None:
        raise IncidentNotFound
    incident, hypotheses = inputs
    result = explain_incident(incident, hypotheses, client)
    save_attempt(db, incident_id, result)
    return build_response(db, incident_id, incident, hypotheses, result.explanation, result.problem)
