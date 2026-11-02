"""Double-entry ledger domain (ADR 0003). Pure functions over value objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from uuid import UUID

from pbip_common.errors import InsufficientFunds, ValidationFailed
from pbip_common.money import Money


class Direction(StrEnum):
    DR = "DR"
    CR = "CR"


class JournalType(StrEnum):
    TRANSFER = "TRANSFER"
    FEE = "FEE"
    REVERSAL = "REVERSAL"
    REIMBURSEMENT = "REIMBURSEMENT"
    SEED = "SEED"


class LedgerKind(StrEnum):
    CUSTOMER = "CUSTOMER"
    SYSTEM = "SYSTEM"


class SystemAccount(StrEnum):
    NETWORK_CLEARING = "NETWORK_CLEARING"
    SUSPENSE = "SUSPENSE"
    FEES_INCOME = "FEES_INCOME"
    GST_PAYABLE = "GST_PAYABLE"
    FRAUD_WRITE_OFF = "FRAUD_WRITE_OFF"
    SEED_FUNDING = "SEED_FUNDING"


@dataclass(frozen=True, slots=True)
class Posting:
    ledger_account_id: UUID
    direction: Direction
    amount: Money


@dataclass(frozen=True, slots=True)
class JournalDraft:
    """A journal to post. Metadata fields drive the customer-facing transaction history."""

    type: JournalType
    postings: tuple[Posting, ...]
    narrative: str
    created_by: str
    transfer_id: UUID | None = None
    channel: str = "INTERNAL"
    merchant: str | None = None
    merchant_code: str | None = None

    @property
    def currency(self) -> str:
        return self.postings[0].amount.currency


def validate_journal(draft: JournalDraft) -> None:
    """Σ DR = Σ CR, ≥ 2 postings, positive amounts, one currency."""
    if len(draft.postings) < 2:
        raise ValidationFailed("a journal needs at least two postings")
    currencies = {p.amount.currency for p in draft.postings}
    if len(currencies) != 1:
        raise ValidationFailed("a journal must be single-currency")
    if any(p.amount.amount_minor <= 0 for p in draft.postings):
        raise ValidationFailed("posting amounts must be positive")
    dr = sum(p.amount.amount_minor for p in draft.postings if p.direction is Direction.DR)
    cr = sum(p.amount.amount_minor for p in draft.postings if p.direction is Direction.CR)
    if dr != cr:
        raise ValidationFailed(f"journal does not balance: DR {dr} != CR {cr}")


@dataclass(slots=True)
class BalanceState:
    """Running balance of one ledger account, as locked for update."""

    ledger_account_id: UUID
    kind: LedgerKind
    ledger_minor: int
    available_minor: int
    version: int = 0

    @property
    def allow_negative(self) -> bool:
        return self.kind is LedgerKind.SYSTEM


def signed(direction: Direction, amount_minor: int) -> int:
    """Customer accounts are bank liabilities: DR reduces, CR increases (ADR 0003)."""
    return -amount_minor if direction is Direction.DR else amount_minor


@dataclass(slots=True)
class PostingResult:
    balances: dict[UUID, BalanceState]
    balance_after: dict[int, int] = field(default_factory=dict)  # posting index → ledger balance


def apply_postings(
    balances: dict[UUID, BalanceState],
    postings: tuple[Posting, ...],
    held_releases: dict[UUID, int] | None = None,
) -> PostingResult:
    """Apply postings to locked balances; raise InsufficientFunds if a customer would go negative.

    `held_releases` lets a hold capture post against funds already reserved: the reserved
    amount is added back to `available` before the debit is applied.
    """
    working = {
        k: BalanceState(v.ledger_account_id, v.kind, v.ledger_minor, v.available_minor, v.version)
        for k, v in balances.items()
    }
    for acct_id, amount in (held_releases or {}).items():
        working[acct_id].available_minor += amount
    after: dict[int, int] = {}
    for i, p in enumerate(postings):
        b = working[p.ledger_account_id]
        delta = signed(p.direction, p.amount.amount_minor)
        b.ledger_minor += delta
        b.available_minor += delta
        after[i] = b.ledger_minor
    for b in working.values():
        if not b.allow_negative and (b.available_minor < 0 or b.ledger_minor < 0):
            raise InsufficientFunds()
    for b in working.values():
        b.version += 1
    return PostingResult(working, after)


def place_hold(balance: BalanceState, amount: Money) -> BalanceState:
    if amount.amount_minor <= 0:
        raise ValidationFailed("hold amount must be positive")
    if not balance.allow_negative and balance.available_minor < amount.amount_minor:
        raise InsufficientFunds()
    return BalanceState(
        balance.ledger_account_id,
        balance.kind,
        balance.ledger_minor,
        balance.available_minor - amount.amount_minor,
        balance.version + 1,
    )


def release_hold(balance: BalanceState, amount: Money) -> BalanceState:
    return BalanceState(
        balance.ledger_account_id,
        balance.kind,
        balance.ledger_minor,
        balance.available_minor + amount.amount_minor,
        balance.version + 1,
    )
