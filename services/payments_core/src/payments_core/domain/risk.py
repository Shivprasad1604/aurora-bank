"""Risk decision model, bands and the fail-safe policy (SPEC 13.5)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol
from uuid import UUID


class RiskBand(StrEnum):
    ALLOW = "ALLOW"
    STEP_UP = "STEP_UP"
    HOLD = "HOLD"
    BLOCK = "BLOCK"


BAND_ORDER = {RiskBand.ALLOW: 0, RiskBand.STEP_UP: 1, RiskBand.HOLD: 2, RiskBand.BLOCK: 3}


def band_for(score: int) -> RiskBand:
    if score >= 850:
        return RiskBand.BLOCK
    if score >= 600:
        return RiskBand.HOLD
    if score >= 300:
        return RiskBand.STEP_UP
    return RiskBand.ALLOW


def max_band(a: RiskBand, b: RiskBand) -> RiskBand:
    return a if BAND_ORDER[a] >= BAND_ORDER[b] else b


@dataclass(frozen=True, slots=True)
class RiskRequest:
    subject_id: UUID
    customer_id: UUID
    amount_minor: int
    transfer_type: str
    source_account_id: UUID
    payee_id: UUID | None
    payee_age_hours: float | None
    device_id: str | None
    city: str | None
    ip: str | None
    questionnaire_flag: bool = False
    currency: str = "INR"


@dataclass(frozen=True, slots=True)
class RiskDecision:
    assessment_id: UUID | None
    score: int
    band: RiskBand
    reasons: list[dict[str, Any]] = field(default_factory=list)
    model_version: str | None = None
    ruleset_version: int | None = None
    decision_source: str = "ENGINE"


class RiskClient(Protocol):
    async def score(self, request: RiskRequest) -> RiskDecision: ...


ENGINE_UNAVAILABLE = {
    "code": "ENGINE_UNAVAILABLE",
    "text": "Our fraud checks are temporarily limited, so we're taking extra care.",
}


def failsafe_decision(request: RiskRequest) -> RiskDecision:
    """Never fail open on money: small payments to established payees pass (scored later),
    medium payments need step-up, large payments are held."""
    if request.transfer_type == "OWN":
        band = RiskBand.ALLOW  # funds stay with the customer (ADR 0004 #5)
    elif (
        request.payee_age_hours is not None
        and request.payee_age_hours > 30 * 24
        and request.amount_minor <= 10_000_00
    ):
        band = RiskBand.ALLOW
    elif request.amount_minor <= 1_00_000_00:
        band = RiskBand.STEP_UP
    else:
        band = RiskBand.HOLD
    score = {RiskBand.ALLOW: 0, RiskBand.STEP_UP: 300, RiskBand.HOLD: 600}[band]
    return RiskDecision(None, score, band, [ENGINE_UNAVAILABLE], None, None, "FAILSAFE")
