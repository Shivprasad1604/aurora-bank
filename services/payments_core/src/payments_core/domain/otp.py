"""One-time passcodes bound to what they authorise (SPEC 12 OTP)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from payments_core.domain.errors import (
    OtpAttemptsExceeded,
    OtpExpired,
    OtpInvalid,
    OtpResendNotAllowed,
)

OTP_TTL = timedelta(minutes=5)
RESEND_AFTER = timedelta(seconds=30)
MAX_RESENDS = 3
MAX_ATTEMPTS = 3


def generate_code() -> str:
    return f"{secrets.randbelow(1_000_000):06d}"


def code_hash(pepper: bytes, challenge_id: UUID, code: str) -> str:
    return hmac.new(pepper, f"{challenge_id}:{code}".encode(), hashlib.sha256).hexdigest()


def binding_hash(
    purpose: str, subject_id: UUID, amount_minor: int, payee_id: UUID | None, customer_id: UUID
) -> str:
    """SHA-256(purpose|subject_id|amount|payee_id|customer_id): the OTP authorises exactly this."""
    raw = f"{purpose}|{subject_id}|{amount_minor}|{payee_id or '-'}|{customer_id}"
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(slots=True)
class Challenge:
    id: UUID
    customer_id: UUID
    purpose: str
    subject_id: UUID
    binding_hash: str
    code_hash: str
    attempts: int
    max_attempts: int
    resend_count: int
    last_sent_at: datetime
    expires_at: datetime
    consumed_at: datetime | None


class VerifyOutcome:
    OK = "OK"


def verify(ch: Challenge, pepper: bytes, code: str, expected_binding: str, now: datetime) -> None:
    """Raises on any failure. Caller persists `attempts` (incremented here) before raising up."""
    if ch.consumed_at is not None:
        raise OtpInvalid("This code has already been used.")
    if ch.attempts >= ch.max_attempts:
        raise OtpAttemptsExceeded()
    if now >= ch.expires_at:
        raise OtpExpired()
    # The binding is checked before the code so a code for another amount/payee never verifies.
    binding_ok = hmac.compare_digest(ch.binding_hash, expected_binding)
    code_ok = hmac.compare_digest(ch.code_hash, code_hash(pepper, ch.id, code))
    if binding_ok and code_ok:
        ch.consumed_at = now
        return
    ch.attempts += 1
    if ch.attempts >= ch.max_attempts:
        raise OtpAttemptsExceeded()
    raise OtpInvalid(attempts_left=ch.max_attempts - ch.attempts)


def check_resend(ch: Challenge, now: datetime) -> None:
    if ch.consumed_at is not None or ch.attempts >= ch.max_attempts:
        raise OtpResendNotAllowed("This request can no longer be confirmed.")
    if ch.resend_count >= MAX_RESENDS:
        raise OtpResendNotAllowed("You have reached the maximum number of codes.")
    if now - ch.last_sent_at < RESEND_AFTER:
        raise OtpResendNotAllowed()
