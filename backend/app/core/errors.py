"""Custom errors, and the handlers that turn every error into one JSON format.

Every error response from the API looks like this:

    {
      "error": {
        "code": "NOT_FOUND",
        "message": "Upload 42 was not found.",
        "details": {},
        "request_id": "3f2a..."
      }
    }

The "code" is for programs (the frontend can check it).
The "message" is for humans.
"""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Our own errors
# ---------------------------------------------------------------------------
# Anywhere in our code we can write:  raise NotFoundError("Upload 42 was not found.")
# and the handler below turns it into a proper HTTP response.


class AppError(Exception):
    """Base class for errors we raise on purpose.

    A subclass only has to set the HTTP status code and a short error code.
    """

    status_code = 500
    code = "INTERNAL_ERROR"
    default_message = "An unexpected error occurred."

    def __init__(self, message: str | None = None, details: dict[str, Any] | None = None) -> None:
        self.message = message or self.default_message
        self.details = details or {}
        super().__init__(self.message)


class NotFoundError(AppError):
    """Something that was asked for does not exist."""

    status_code = 404
    code = "NOT_FOUND"
    default_message = "The requested resource was not found."


# ---------------------------------------------------------------------------
# Building the JSON response
# ---------------------------------------------------------------------------


def build_error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Create the JSON error response. All handlers below use this one function."""
    # The middleware stores the request ID on the request (see middleware.py).
    request_id = getattr(request.state, "request_id", None)

    body = {
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "request_id": request_id,
        }
    }

    response_headers = dict(headers or {})
    if request_id:
        response_headers["X-Request-ID"] = request_id

    return JSONResponse(status_code=status_code, content=body, headers=response_headers)


# ---------------------------------------------------------------------------
# Handlers: each one catches one kind of error
# ---------------------------------------------------------------------------


async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    """Errors we raised on purpose (NotFoundError and so on)."""
    return build_error_response(request, exc.status_code, exc.code, exc.message, exc.details)


async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """The request has the wrong shape, e.g. text where a number was expected."""
    problems = []
    for error in exc.errors():
        problems.append(
            {
                "location": list(error["loc"]),  # where the problem is, e.g. ["path", "item_id"]
                "message": error["msg"],  # what is wrong
            }
        )
    return build_error_response(
        request,
        status_code=422,
        code="VALIDATION_ERROR",
        message="The request is invalid.",
        details={"problems": problems},
    )


async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Errors raised by the framework itself, such as an unknown URL or a wrong method."""
    codes = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}
    code = codes.get(exc.status_code, "HTTP_ERROR")
    return build_error_response(request, exc.status_code, code, str(exc.detail))


async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    """Any other error (a bug). Log everything, but tell the user almost nothing."""
    request_id = getattr(request.state, "request_id", None)
    logger.error("Unexpected error (request_id=%s)", request_id, exc_info=exc)
    return build_error_response(
        request,
        status_code=500,
        code="INTERNAL_ERROR",
        message="An unexpected error occurred.",
    )


def register_exception_handlers(application: FastAPI) -> None:
    """Connect each handler to the kind of error it should catch."""
    application.add_exception_handler(AppError, handle_app_error)
    application.add_exception_handler(RequestValidationError, handle_validation_error)
    application.add_exception_handler(StarletteHTTPException, handle_http_exception)
    application.add_exception_handler(Exception, handle_unexpected_error)
