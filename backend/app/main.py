"""FastAPI application entry point."""

import logging

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.logging import setup_logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1")


class HealthResponse(BaseModel):
    """Response body for the health check endpoint."""

    status: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Report that the API process is running."""
    return HealthResponse(status="ok")


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    setup_logging(settings.log_level)

    application = FastAPI(title=settings.app_name, version="0.1.0")
    application.include_router(router)

    logger.info(
        "%s started (environment=%s, log_level=%s, max_upload_mb=%d)",
        settings.app_name,
        settings.environment,
        settings.log_level,
        settings.max_upload_size_mb,
    )
    return application


app = create_app()
