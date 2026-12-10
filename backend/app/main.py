"""FastAPI application entry point."""

import logging

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.size_limit import upload_size_middleware
from app.api.uploads import router as uploads_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middleware import request_id_middleware

logger = logging.getLogger(__name__)

# All our API URLs start with /api/v1
router = APIRouter(prefix="/api/v1")


class HealthResponse(BaseModel):
    """The shape of the health check response."""

    status: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Report that the API is running."""
    return HealthResponse(status="ok")


def create_app() -> FastAPI:
    """Build the FastAPI application and connect all the parts."""
    settings = get_settings()
    setup_logging(settings.log_level)

    application = FastAPI(title=settings.app_name, version="0.1.0")

    # Run request_id_middleware around every request.
    application.add_middleware(BaseHTTPMiddleware, dispatch=upload_size_middleware)
    application.add_middleware(BaseHTTPMiddleware, dispatch=request_id_middleware)

    # Make every error use the same JSON format.
    register_exception_handlers(application)

    # Add our URLs.
    application.include_router(router)
    application.include_router(uploads_router)

    logger.info(
        "%s started (environment=%s, log_level=%s, max_upload_mb=%d)",
        settings.app_name,
        settings.environment,
        settings.log_level,
        settings.max_upload_size_mb,
    )
    return application


# uvicorn looks for this variable: "app.main:app"
app = create_app()
