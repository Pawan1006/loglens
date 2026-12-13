"""Public facts about this LogLens server, such as its limits. The Help page shows them.

Nothing here is secret and nothing depends on who asks, so no session is needed or created.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.services import limits

router = APIRouter(prefix="/api/v1", tags=["info"])


class InfoResponse(BaseModel):
    max_upload_size_mb: int
    max_uploads_per_visitor: int  # uploads one visitor can keep at the same time
    max_active_jobs_per_visitor: int  # analyses one visitor can have waiting or running
    session_days: int  # how long the browser keeps the session cookie
    ai_model: str  # the name of the local AI model (never its address)


@router.get("/info", response_model=InfoResponse)
def get_info(settings: Annotated[Settings, Depends(get_settings)]) -> InfoResponse:
    """The limits and settings that a person using LogLens should know about."""
    return InfoResponse(
        max_upload_size_mb=settings.max_upload_size_mb,
        max_uploads_per_visitor=limits.MAX_UPLOADS_PER_VISITOR,
        max_active_jobs_per_visitor=limits.MAX_ACTIVE_JOBS_PER_VISITOR,
        session_days=settings.session_days,
        ai_model=settings.ollama_model,
    )
