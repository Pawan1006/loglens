"""Reject oversized uploads early, before the request body is read."""

from collections.abc import Awaitable, Callable

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.responses import Response

from app.api.uploads import FileTooLarge
from app.core.config import get_settings

UPLOAD_PATH = "/api/v1/uploads"

# A multipart request is a little bigger than the file inside it (boundaries, form fields).
# This allowance stops us from rejecting a file that is exactly at the limit.
OVERHEAD_BYTES = 64 * 1024


async def upload_size_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Answer 413 at once when the declared request size is far over the upload limit."""
    if request.method == "POST" and request.url.path == UPLOAD_PATH:
        declared = request.headers.get("content-length", "")
        limit = get_settings().max_upload_size_bytes + OVERHEAD_BYTES

        # If the header is missing or not a number, do nothing here. The streaming check
        # in the storage service is still there as the final guard.
        if declared.isdigit() and int(declared) > limit:
            return JSONResponse(
                status_code=FileTooLarge.status_code,
                content={
                    "error": {
                        "code": FileTooLarge.code,
                        "message": FileTooLarge.default_message,
                        "details": {},
                        "request_id": getattr(request.state, "request_id", None),
                    }
                },
            )

    return await call_next(request)
