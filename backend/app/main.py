"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.deps import get_session_factory
from app.api.explanations import router as explanations_router
from app.api.info import router as info_router
from app.api.jobs import router as jobs_router
from app.api.reports import router as reports_router
from app.api.results import router as results_router
from app.api.size_limit import upload_size_middleware
from app.api.uploads import router as uploads_router
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.core.middleware import request_id_middleware
from app.services.worker import Worker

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


def create_app(start_worker: bool = True) -> FastAPI:
    """Build the FastAPI application and connect all the parts.

    start_worker=False builds an app without the background worker (tests use this).
    """
    settings = get_settings()
    setup_logging(settings.log_level)

    # The worker runs only if the caller wants it AND the setting allows it.
    run_worker = start_worker and settings.run_worker

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        """Start the worker when the server starts and stop it when the server stops."""
        worker = None
        if run_worker:
            worker = Worker(get_session_factory(), settings.data_dir)
            worker.start()
        application.state.worker = worker  # None when the worker is off

        try:
            yield  # the server runs while we are paused here
        finally:
            if worker is not None:
                worker.stop()

    application = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

    # Run request_id_middleware around every request.
    application.add_middleware(BaseHTTPMiddleware, dispatch=upload_size_middleware)
    application.add_middleware(BaseHTTPMiddleware, dispatch=request_id_middleware)

    # Make every error use the same JSON format.
    register_exception_handlers(application)

    # Add our URLs.
    application.include_router(router)
    application.include_router(uploads_router)
    application.include_router(info_router)
    application.include_router(jobs_router)
    application.include_router(explanations_router)
    application.include_router(results_router)
    application.include_router(reports_router)

    logger.info(
        "%s started (environment=%s, log_level=%s, max_upload_mb=%d, worker=%s)",
        settings.app_name,
        settings.environment,
        settings.log_level,
        settings.max_upload_size_mb,
        "on" if run_worker else "off",
    )
    return application


# uvicorn looks for this variable: "app.main:app"
app = create_app()
