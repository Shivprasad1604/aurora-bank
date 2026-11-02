"""Domain errors and their RFC 9457 problem+json mapping.

Every error has a stable machine-readable `code`; clients branch on the code, never on
the human-readable title. Unexpected exceptions become a generic 500 with only the trace
id, so stack traces and internals never reach clients.
"""

from __future__ import annotations

from typing import Any, ClassVar

import structlog
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_JSON = "application/problem+json"
log = structlog.get_logger(__name__)


class DomainError(Exception):
    """Base for expected business errors."""

    status: ClassVar[int] = 400
    code: ClassVar[str] = "BAD_REQUEST"
    title: ClassVar[str] = "The request could not be processed."

    def __init__(self, detail: str | None = None, **extra: Any) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.extra = extra


class NotFound(DomainError):
    status = 404
    code = "NOT_FOUND"
    title = "The requested resource was not found."


class Forbidden(DomainError):
    status = 403
    code = "FORBIDDEN"
    title = "You are not allowed to perform this action."


class Unauthorized(DomainError):
    status = 401
    code = "UNAUTHENTICATED"
    title = "Authentication is required."


class Conflict(DomainError):
    status = 409
    code = "CONFLICT"
    title = "The request conflicts with the current state."


class ValidationFailed(DomainError):
    status = 422
    code = "VALIDATION_FAILED"
    title = "The request is invalid."


class RateLimited(DomainError):
    status = 429
    code = "RATE_LIMITED"
    title = "Too many requests. Please try again later."


class IdempotencyMismatch(Conflict):
    code = "IDEMPOTENCY_MISMATCH"
    title = "This Idempotency-Key was already used with a different request."


class IdempotencyKeyRequired(DomainError):
    status = 400
    code = "IDEMPOTENCY_KEY_REQUIRED"
    title = "An Idempotency-Key header is required."


class InsufficientFunds(DomainError):
    status = 422
    code = "INSUFFICIENT_FUNDS"
    title = "There is not enough available balance."


class IllegalStateTransition(Conflict):
    code = "ILLEGAL_STATE_TRANSITION"
    title = "This action is not allowed in the current state."


class ServiceUnavailable(DomainError):
    status = 503
    code = "SERVICE_UNAVAILABLE"
    title = "A dependency is temporarily unavailable."


def problem(
    status: int,
    code: str,
    title: str,
    detail: str | None,
    trace_id: str | None,
    instance: str | None = None,
    **extra: Any,
) -> JSONResponse:
    """Build an RFC 9457 response."""
    body: dict[str, Any] = {
        "type": f"https://errors.aurora.example/{code.lower().replace('_', '-')}",
        "title": title,
        "status": status,
        "code": code,
        "trace_id": trace_id,
    }
    if detail:
        body["detail"] = detail
    if instance:
        body["instance"] = instance
    body.update(extra)
    headers = {"Retry-After": "60"} if status == 429 else None
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


def _trace_id(request: Request) -> str | None:
    value = getattr(request.state, "trace_id", None)
    return value if isinstance(value, str) else request.headers.get("x-trace-id")


def install_error_handlers(app: FastAPI) -> None:
    """Map domain, validation, HTTP and unexpected errors to problem+json."""

    @app.exception_handler(DomainError)
    async def _domain(request: Request, exc: DomainError) -> JSONResponse:
        return problem(
            exc.status,
            exc.code,
            exc.title,
            exc.detail,
            _trace_id(request),
            request.url.path,
            **exc.extra,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "loc": [str(p) for p in e.get("loc", ())],
                "msg": e.get("msg", ""),
                "type": e.get("type", ""),
            }
            for e in exc.errors()
        ]
        return problem(
            422,
            "VALIDATION_FAILED",
            ValidationFailed.title,
            None,
            _trace_id(request),
            request.url.path,
            errors=errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {
            401: "UNAUTHENTICATED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            405: "METHOD_NOT_ALLOWED",
        }.get(exc.status_code, "HTTP_ERROR")
        return problem(
            exc.status_code, code, str(exc.detail), None, _trace_id(request), request.url.path
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        log.exception("unhandled_error", path=request.url.path)
        return problem(
            500,
            "INTERNAL_ERROR",
            "Something went wrong. Please quote the reference id.",
            None,
            _trace_id(request),
            request.url.path,
        )
