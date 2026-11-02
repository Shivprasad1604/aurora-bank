"""Transfer state machine, fees, limits and the scam questionnaire (SPEC UC-04)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from pbip_common.errors import IllegalStateTransition
from pbip_common.money import Money, gst_on

from payments_core.domain.errors import (
    AmountTooSmall,
    LimitExceeded,
    PayeeCoolingLimit,
)


class TransferType(StrEnum):
    OWN = "OWN"
    INTERNAL = "INTERNAL"
    EXTERNAL = "EXTERNAL"


class TransferStatus(StrEnum):
    INITIATED = "INITIATED"
    RISK_SCORED = "RISK_SCORED"
    AWAITING_AUTH = "AWAITING_AUTH"
    AUTHORISED = "AUTHORISED"
    HELD = "HELD"
    FUNDS_RESERVED = "FUNDS_RESERVED"
    SENT_TO_NETWORK = "SENT_TO_NETWORK"
    POSTED = "POSTED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    BLOCKED = "BLOCKED"
    REVERSED = "REVERSED"


S = TransferStatus
TERMINAL = frozenset({S.COMPLETED, S.CANCELLED, S.BLOCKED, S.REVERSED})

# Explicit transition table. Anything not listed is illegal.
TRANSITIONS: dict[TransferStatus, frozenset[TransferStatus]] = {
    S.INITIATED: frozenset({S.RISK_SCORED, S.CANCELLED}),
    S.RISK_SCORED: frozenset({S.AWAITING_AUTH, S.BLOCKED, S.CANCELLED}),
    S.AWAITING_AUTH: frozenset({S.AUTHORISED, S.CANCELLED, S.BLOCKED}),
    S.AUTHORISED: frozenset({S.HELD, S.FUNDS_RESERVED, S.POSTED, S.BLOCKED}),
    # A held payment is released (→ reserve/post) or rejected by fraud operations.
    S.HELD: frozenset({S.FUNDS_RESERVED, S.POSTED, S.REVERSED, S.CANCELLED}),
    S.FUNDS_RESERVED: frozenset({S.SENT_TO_NETWORK, S.REVERSED}),
    S.SENT_TO_NETWORK: frozenset({S.POSTED, S.REVERSED}),
    S.POSTED: frozenset({S.COMPLETED}),
    S.COMPLETED: frozenset(),
    S.CANCELLED: frozenset(),
    S.BLOCKED: frozenset(),
    S.REVERSED: frozenset(),
}


def check_transition(current: TransferStatus, target: TransferStatus, ttype: TransferType) -> None:
    if target not in TRANSITIONS[current]:
        raise IllegalStateTransition(f"{current} → {target} is not allowed")
    # OWN/INTERNAL never go through the network.
    if ttype is not TransferType.EXTERNAL and target in (S.FUNDS_RESERVED, S.SENT_TO_NETWORK):
        raise IllegalStateTransition(f"{ttype} transfers do not use the network")
    if ttype is TransferType.EXTERNAL and current in (S.AUTHORISED, S.HELD) and target is S.POSTED:
        raise IllegalStateTransition("external transfers must reserve funds and go to the network")


class NextAction(StrEnum):
    QUESTIONNAIRE = "QUESTIONNAIRE"
    OTP = "OTP"
    CONFIRM = "CONFIRM"
    NONE = "NONE"


def external_fee(amount: Money) -> tuple[Money, Money]:
    """₹2.50 below ₹10,000, ₹5 from ₹10,000 (ADR 0004 #3); GST 18% HALF_EVEN on the fee."""
    fee = (
        Money(250, amount.currency)
        if amount.amount_minor < 10_000_00
        else Money(500, amount.currency)
    )
    return fee, gst_on(fee)


def fees_for(ttype: TransferType, amount: Money) -> tuple[Money, Money]:
    if ttype is TransferType.EXTERNAL:
        return external_fee(amount)
    return Money.zero(amount.currency), Money.zero(amount.currency)


@dataclass(frozen=True, slots=True)
class Limits:
    per_txn_minor: int
    daily_amount_minor: int
    daily_count: int
    cooling_payee_24h_minor: int
    min_amount_minor: int


@dataclass(frozen=True, slots=True)
class Usage:
    today_amount_minor: int
    today_count: int
    payee_24h_amount_minor: int


def check_limits(amount: Money, limits: Limits, usage: Usage, payee_cooling: bool) -> None:
    a = amount.amount_minor
    if a < limits.min_amount_minor:
        raise AmountTooSmall()
    if a > limits.per_txn_minor:
        raise LimitExceeded("The maximum for a single transfer is ₹2,00,000.", limit="PER_TXN")
    if usage.today_amount_minor + a > limits.daily_amount_minor:
        raise LimitExceeded(
            "This would exceed your daily limit of ₹5,00,000.", limit="DAILY_AMOUNT"
        )
    if usage.today_count + 1 > limits.daily_count:
        raise LimitExceeded("You have reached the daily number of transfers.", limit="DAILY_COUNT")
    if payee_cooling and usage.payee_24h_amount_minor + a > limits.cooling_payee_24h_minor:
        raise PayeeCoolingLimit()


QUESTIONS = (
    ("asked_to_move_money", "Has anyone asked you to move money to keep it safe?"),
    ("contacted_unexpectedly", "Were you contacted unexpectedly about this payment?"),
    ("promised_returns", "Were you promised unusually high returns or a prize?"),
)


def questionnaire_flag(answers: dict[str, bool]) -> bool:
    """Any 'yes' raises the decision to HOLD (SPEC UC-04)."""
    return any(bool(answers.get(k)) for k, _ in QUESTIONS)
