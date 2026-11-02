"""Accounts and customer reference data."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class AccountView:
    id: UUID
    customer_id: UUID
    type: str
    nickname: str | None
    last4: str
    currency: str
    status: str
    ledger_account_id: UUID
    ledger_minor: int
    available_minor: int


@dataclass(frozen=True, slots=True)
class TransactionView:
    id: UUID
    account_id: UUID
    direction: str
    amount_minor: int
    currency: str
    balance_after_minor: int
    category: str
    description: str
    merchant_code: str | None
    channel: str
    transfer_id: UUID | None
    posted_at: datetime


@dataclass(frozen=True, slots=True)
class TransactionFilter:
    date_from: date | None = None
    date_to: date | None = None
    text: str | None = None
    category: str | None = None
    direction: str | None = None
    min_amount_minor: int | None = None
    max_amount_minor: int | None = None


@dataclass(frozen=True, slots=True)
class CustomerRef:
    customer_id: UUID
    keycloak_sub: str
    display_name: str
    tier: str
    outgoing_frozen: bool


class AccountsRepository(Protocol):
    async def customer_by_sub(self, sub: str) -> CustomerRef | None: ...

    async def customer(self, customer_id: UUID) -> CustomerRef | None: ...

    async def list_accounts(self, customer_id: UUID) -> list[AccountView]: ...

    async def get_account(self, customer_id: UUID, account_id: UUID) -> AccountView | None: ...

    async def list_transactions(
        self,
        account: AccountView,
        flt: TransactionFilter,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[TransactionView]: ...


def mask_last4(account_number: str) -> str:
    return account_number[-4:]
