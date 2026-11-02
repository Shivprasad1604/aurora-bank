"""Ledger persistence port, implemented in infrastructure."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Protocol
from uuid import UUID

from payments_core.domain.ledger.model import BalanceState, JournalDraft, SystemAccount


class HoldRecord(Protocol):
    id: UUID
    ledger_account_id: UUID
    transfer_id: UUID | None
    amount_minor: int
    status: str


class LedgerRepository(Protocol):
    async def lock_balances(self, ledger_account_ids: Sequence[UUID]) -> dict[UUID, BalanceState]:
        """SELECT … FOR UPDATE in ascending id order (deadlock-free)."""
        ...

    async def save_balances(self, balances: Iterable[BalanceState]) -> None: ...

    async def insert_journal(
        self,
        journal_id: UUID,
        draft: JournalDraft,
        posted_at: datetime,
        balance_after: dict[int, int],
    ) -> None: ...

    async def ledger_account_for(self, account_id: UUID) -> UUID: ...

    async def owners(self, ledger_account_ids: Sequence[UUID]) -> dict[UUID, tuple[UUID, UUID]]:
        """ledger_account_id → (account_id, customer_id) for customer ledger accounts."""
        ...

    async def system_account(self, code: SystemAccount) -> UUID: ...

    async def insert_hold(
        self,
        hold_id: UUID,
        ledger_account_id: UUID,
        transfer_id: UUID | None,
        amount_minor: int,
        expires_at: datetime,
        now: datetime,
    ) -> None: ...

    async def lock_hold(self, hold_id: UUID) -> HoldRecord | None: ...

    async def set_hold_status(self, hold_id: UUID, status: str, now: datetime) -> None: ...
