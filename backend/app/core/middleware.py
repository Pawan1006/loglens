"""Middleware: code that runs around every request.

This one gives each request a unique ID and writes one log line per request.
"""

import logging
import time
import uuid

from fastapi import Request, Response
from starlette.middleware.base import RequestResponseEndpoint

logger = logging.getLogger(__name__)


async def request_id_middleware(request: Request, call_next: RequestResponseEndpoint) -> Response:
    """Add a unique ID to the request and the response, and log the request."""
    # 1. Make a random ID for this request, and store it on the request
    #    so that error handlers can include it in their responses.
    request_id = uuid.uuid4().hex
    request.state.request_id = request_id

    # 2. Let the rest of the application handle the request, and time it.
    start_time = time.perf_counter()
    response = await call_next(request)
    duration_ms = (time.perf_counter() - start_time) * 1000

    # 3. Send the ID back to the caller in a response header.
    response.headers["X-Request-ID"] = request_id

    # 4. Write one log line. We log only the path (no query string),
    #    because query strings can contain secrets.
    logger.info(
        "[%s] %s %s -> %d (%.1f ms)",
        request_id,
        request.method,
        request.url.path,
        response.status_code,
        duration_ms,
    )
    return response
