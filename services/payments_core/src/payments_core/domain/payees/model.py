"""Payee rules: name check (beneficiary name look-up), lifecycle and masking."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from rapidfuzz import fuzz

COOLING_PERIOD = timedelta(hours=24)
MAX_ACTIVE_PAYEES = 100
BANK_CODE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
ACCOUNT_NUMBER = re.compile(r"^[0-9]{9,18}$")
AURORA_BANK_CODE = "AURA0000001"
_TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "smt", "kumari", "prof", "m/s"}


class NameCheckResult(StrEnum):
    MATCH = "MATCH"
    CLOSE_MATCH = "CLOSE_MATCH"
    NO_MATCH = "NO_MATCH"
    NOT_FOUND = "NOT_FOUND"


class PayeeStatus(StrEnum):
    PENDING = "PENDING"  # awaiting OTP
    COOLING = "COOLING"
    ACTIVE = "ACTIVE"
    DELETED = "DELETED"


def normalise_name(name: str) -> str:
    """Lower-case, strip accents, punctuation and honorifics, collapse spaces."""
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return " ".join(t for t in text.split() if t not in _TITLES)


def name_check(entered: str, holder: str | None) -> tuple[NameCheckResult, int]:
    """`token_sort_ratio` on normalised names: ≥ 90 MATCH, 70–89 CLOSE_MATCH, < 70 NO_MATCH."""
    if holder is None:
        return NameCheckResult.NOT_FOUND, 0
    score = round(fuzz.token_sort_ratio(normalise_name(entered), normalise_name(holder)))
    if score >= 90:
        return NameCheckResult.MATCH, score
    if score >= 70:
        return NameCheckResult.CLOSE_MATCH, score
    return NameCheckResult.NO_MATCH, score


def mask_name(name: str) -> str:
    """'Rahul Mehta' → 'Rahul M****' — enough to recognise, not enough to harvest."""
    parts = name.split()
    if not parts:
        return ""
    head = parts[0]
    rest = [p[0] + "*" * max(1, len(p) - 1) for p in parts[1:]]
    return " ".join([head, *rest])


def effective_status(status: str, cooling_until: datetime | None, now: datetime) -> PayeeStatus:
    """COOLING turns ACTIVE when the cooling period ends, even before the activation job runs."""
    s = PayeeStatus(status)
    if s is PayeeStatus.COOLING and cooling_until is not None and cooling_until <= now:
        return PayeeStatus.ACTIVE
    return s


@dataclass(frozen=True, slots=True)
class PayeeView:
    id: str
    customer_id: str
    display_name: str
    last4: str
    bank_code: str
    is_internal: bool
    internal_account_id: str | None
    status: PayeeStatus
    cooling_until: datetime | None
    name_check_result: str
    name_check_score: int
    matched_name_masked: str | None
    no_match_acknowledged: bool
    account_number_hmac: str
    created_at: datetime
