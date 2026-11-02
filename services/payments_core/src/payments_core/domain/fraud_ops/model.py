"""Fraud operations rules (SPEC UC-10): priorities, SLAs, lifecycles, masking."""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum

from pbip_common.errors import Conflict, Forbidden


class Priority(StrEnum):
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"


class AlertStatus(StrEnum):
    NEW = "NEW"
    ASSIGNED = "ASSIGNED"
    IN_REVIEW = "IN_REVIEW"
    RESOLVED = "RESOLVED"
    AUTO_CLOSED = "AUTO_CLOSED"


class CaseStatus(StrEnum):
    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    CLOSED = "CLOSED"


class Outcome(StrEnum):
    GENUINE = "GENUINE"
    FRAUD_ATO = "FRAUD_ATO"
    SCAM_APP = "SCAM_APP"


SLA: dict[Priority, tuple[timedelta, timedelta]] = {
    Priority.CRITICAL: (timedelta(minutes=15), timedelta(hours=2)),
    Priority.HIGH: (timedelta(hours=1), timedelta(hours=8)),
    Priority.MEDIUM: (timedelta(hours=4), timedelta(hours=24)),
}
CASE_LINK_WINDOW = timedelta(hours=24)
HIGH_VALUE_CLOSE_MINOR = 1_00_000_00  # closing above ₹1,00,000 at risk needs a supervisor
AUTO_RELEASE_MAX_SCORE = 750  # "Confirm" auto-releases a held payment only below this score
OPEN_ALERT = (AlertStatus.NEW, AlertStatus.ASSIGNED, AlertStatus.IN_REVIEW)

ALERT_TRANSITIONS: dict[AlertStatus, set[AlertStatus]] = {
    AlertStatus.NEW: {AlertStatus.ASSIGNED, AlertStatus.RESOLVED, AlertStatus.AUTO_CLOSED},
    AlertStatus.ASSIGNED: {
        AlertStatus.IN_REVIEW,
        AlertStatus.ASSIGNED,
        AlertStatus.RESOLVED,
        AlertStatus.AUTO_CLOSED,
    },
    AlertStatus.IN_REVIEW: {AlertStatus.RESOLVED, AlertStatus.AUTO_CLOSED, AlertStatus.ASSIGNED},
    AlertStatus.RESOLVED: set(),
    AlertStatus.AUTO_CLOSED: set(),
}


def priority_for(band: str | None, score: int) -> Priority:
    if band == "BLOCK":
        return Priority.CRITICAL
    if band == "HOLD" and score >= 750:
        return Priority.HIGH
    return Priority.MEDIUM


def sla_due(priority: Priority, created: datetime) -> tuple[datetime, datetime]:
    pickup, resolve = SLA[priority]
    return created + pickup, created + resolve


def check_alert(current: str, target: AlertStatus) -> None:
    if target not in ALERT_TRANSITIONS[AlertStatus(current)]:
        raise Conflict(f"alert cannot move from {current} to {target}")


def needs_close_approval(amount_at_risk_minor: int) -> bool:
    return amount_at_risk_minor > HIGH_VALUE_CLOSE_MINOR


def ensure_maker_checker(maker: str, checker: str) -> None:
    if maker == checker:
        raise MakerCheckerViolation()


class MakerCheckerViolation(Forbidden):
    code = "MAKER_CHECKER"
    title = "The approver must be a different person from the requester."


def mask_display_name(name: str) -> str:
    """Staff UIs show initials only until a reasoned 'reveal' (SPEC 5.3)."""
    return " ".join(f"{p[0]}." for p in name.split() if p) or "—"
