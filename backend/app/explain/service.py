"""The database side of explanations: load an incident, and store the AI attempts.

Only this module reads and writes the explanation tables. The prompt text is never stored,
only its hash.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Hypothesis, Incident, LlmExplanation
from app.explain.adapter import hypotheses_input, incident_input
from app.explain.generate import ExplanationResult

STATUS_OK = "ok"  # the model's paragraph passed every check
STATUS_FALLBACK = "fallback"  # the model answered, but the checks rejected it
STATUS_FAILED = "failed"  # the model could not be reached, or took too long

# generate.py starts its problem text with this when every answer was rejected.
REJECTED_PREFIX = "The model's answer was rejected"


def load_inputs(
    db: Session, incident_id: int
) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """The incident and its hypotheses as plain dicts, or None if there is no such incident."""
    incident = db.get(Incident, incident_id)
    if incident is None:
        return None
    query = select(Hypothesis).where(Hypothesis.incident_id == incident_id)
    rows = list(db.scalars(query))
    return incident_input(incident), hypotheses_input(rows)


def llm_status(result: ExplanationResult) -> str:
    """How an attempt ended: ok, fallback or failed."""
    if result.narrative is not None:
        return STATUS_OK
    if (result.problem or "").startswith(REJECTED_PREFIX):
        return STATUS_FALLBACK
    return STATUS_FAILED


def save_attempt(db: Session, incident_id: int, result: ExplanationResult) -> LlmExplanation | None:
    """Store one attempt. Returns None if the model was never asked (nothing to record)."""
    if result.attempts == 0:
        return None
    row = LlmExplanation(
        incident_id=incident_id,
        model=result.model or "",
        prompt_hash=result.prompt_hash or "",
        status=llm_status(result),
        grounded=result.narrative is not None,  # True only if every check passed
        explanation=result.narrative or "",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def latest_ok(db: Session, incident_id: int) -> LlmExplanation | None:
    """The newest accepted AI paragraph of an incident, if there is one."""
    query = select(LlmExplanation).where(
        LlmExplanation.incident_id == incident_id, LlmExplanation.status == STATUS_OK
    )
    return db.scalars(query.order_by(LlmExplanation.id.desc()).limit(1)).first()


def latest_attempt(db: Session, incident_id: int) -> LlmExplanation | None:
    """The newest attempt of any status, if the model was ever asked."""
    query = select(LlmExplanation).where(LlmExplanation.incident_id == incident_id)
    return db.scalars(query.order_by(LlmExplanation.id.desc()).limit(1)).first()
