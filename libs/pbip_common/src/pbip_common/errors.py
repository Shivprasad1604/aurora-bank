"""Domain errors and their RFC 9457 problem+json mapping.

Every error has a stable machine-readable `code`; clients branch on the code, never on
the human-readable title. Pure Python (usable from domain code); the HTTP mapping lives in
`pbip_common.http_errors`.
"""

from __future__ import annotations

from typing import Any, ClassVar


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
