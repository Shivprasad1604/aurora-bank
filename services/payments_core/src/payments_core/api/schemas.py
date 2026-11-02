"""API response/request models shared by routers."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.money import MoneyModel
from pydantic import BaseModel, ConfigDict

from payments_core.domain.accounts.model import AccountView, TransactionView


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AccountOut(Strict):
    id: UUID
    type: str
    nickname: str | None
    last4: str
    currency: str
    status: str
    ledger_balance: MoneyModel
    available_balance: MoneyModel

    @classmethod
    def of(cls, a: AccountView) -> AccountOut:
        return cls(
            id=a.id,
            type=a.type,
            nickname=a.nickname,
            last4=a.last4,
            currency=a.currency,
            status=a.status,
            ledger_balance=MoneyModel(amount_minor=a.ledger_minor, currency=a.currency),
            available_balance=MoneyModel(amount_minor=a.available_minor, currency=a.currency),
        )


class AccountsOut(Strict):
    items: list[AccountOut]


class TransactionOut(Strict):
    id: UUID
    account_id: UUID
    direction: str
    amount: MoneyModel
    balance_after: MoneyModel
    category: str
    description: str
    merchant_code: str | None
    channel: str
    transfer_id: UUID | None
    posted_at: datetime

    @classmethod
    def of(cls, r: TransactionView) -> TransactionOut:
        return cls(
            id=r.id,
            account_id=r.account_id,
            direction=r.direction,
            amount=MoneyModel(amount_minor=r.amount_minor, currency=r.currency),
            balance_after=MoneyModel(amount_minor=r.balance_after_minor, currency=r.currency),
            category=r.category,
            description=r.description,
            merchant_code=r.merchant_code,
            channel=r.channel,
            transfer_id=r.transfer_id,
            posted_at=r.posted_at,
        )


class TransactionsOut(Strict):
    items: list[TransactionOut]
    next_cursor: str | None = None


class ReconciliationOut(Strict):
    id: UUID
    run_at: datetime
    journals_checked: int
    breaks_found: int
    details: dict[str, Any]


class AuditEventOut(BaseModel):
    seq: int
    id: UUID
    occurred_at: datetime
    actor_type: str
    actor_id: str | None
    action: str
    entity_type: str
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None
    hash: str


class AuditPageOut(Strict):
    items: list[AuditEventOut]
    next_cursor: str | None = None


class ChainOut(Strict):
    valid: bool
    checked: int
    first_broken_seq: int | None
