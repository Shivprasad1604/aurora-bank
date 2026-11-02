"""SQL implementation of the ledger port."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.categories import default_categoriser
from pbip_common.errors import NotFound
from pbip_common.ids import uuid7
from sqlalchemy import select, update

from payments_core.domain.ledger.model import (
    BalanceState,
    JournalDraft,
    LedgerKind,
    SystemAccount,
)
from payments_core.infrastructure import tables as t
from payments_core.infrastructure.db import SqlTx

_system_cache: dict[str, UUID] = {}


class SqlLedgerRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session
        self._clock = tx.clock

    async def lock_balances(self, ledger_account_ids: Sequence[UUID]) -> dict[UUID, BalanceState]:
        ids = sorted(set(ledger_account_ids))
        rows = (
            await self._s.execute(
                select(t.balances, t.ledger_accounts.c.kind)
                .join(t.ledger_accounts, t.ledger_accounts.c.id == t.balances.c.ledger_account_id)
                .where(t.balances.c.ledger_account_id.in_(ids))
                .order_by(t.balances.c.ledger_account_id)
                .with_for_update(of=t.balances)
            )
        ).all()
        found = {
            r.ledger_account_id: BalanceState(
                r.ledger_account_id,
                LedgerKind(r.kind),
                r.ledger_minor,
                r.available_minor,
                r.version,
            )
            for r in rows
        }
        missing = set(ids) - set(found)
        if missing:
            raise NotFound(f"ledger accounts not found: {sorted(map(str, missing))}")
        return found

    async def save_balances(self, balances: Iterable[BalanceState]) -> None:
        now = self._clock.now()
        for b in balances:
            await self._s.execute(
                update(t.balances)
                .where(t.balances.c.ledger_account_id == b.ledger_account_id)
                .values(
                    ledger_minor=b.ledger_minor,
                    available_minor=b.available_minor,
                    version=b.version,
                    updated_at=now,
                )
            )

    async def insert_journal(
        self,
        journal_id: UUID,
        draft: JournalDraft,
        posted_at: datetime,
        balance_after: dict[int, int],
    ) -> None:
        category = default_categoriser().categorise(draft.merchant_code, draft.channel)
        await self._s.execute(
            t.journals.insert().values(
                id=journal_id,
                type=draft.type.value,
                transfer_id=draft.transfer_id,
                narrative=draft.narrative[:200],
                channel=draft.channel,
                merchant=draft.merchant,
                merchant_code=draft.merchant_code,
                category=category,
                currency=draft.currency,
                posted_at=posted_at,
                created_by=draft.created_by,
            )
        )
        rows: list[dict[str, Any]] = [
            {
                "id": uuid7(),
                "journal_id": journal_id,
                "ledger_account_id": p.ledger_account_id,
                "direction": p.direction.value,
                "amount_minor": p.amount.amount_minor,
                "balance_after_minor": balance_after[i],
                "posted_at": posted_at,
            }
            for i, p in enumerate(draft.postings)
        ]
        await self._s.execute(t.journal_entries.insert(), rows)

    async def ledger_account_for(self, account_id: UUID) -> UUID:
        value = await self._s.scalar(
            select(t.ledger_accounts.c.id).where(t.ledger_accounts.c.account_id == account_id)
        )
        if value is None:
            raise NotFound("account not found")
        return UUID(str(value))

    async def owners(self, ledger_account_ids: Sequence[UUID]) -> dict[UUID, tuple[UUID, UUID]]:
        rows = (
            await self._s.execute(
                select(
                    t.ledger_accounts.c.id,
                    t.accounts.c.id.label("account_id"),
                    t.accounts.c.customer_id,
                )
                .join(t.accounts, t.accounts.c.id == t.ledger_accounts.c.account_id)
                .where(t.ledger_accounts.c.id.in_(list(ledger_account_ids)))
            )
        ).all()
        return {r.id: (r.account_id, r.customer_id) for r in rows}

    async def system_account(self, code: SystemAccount) -> UUID:
        if code.value not in _system_cache:
            value = await self._s.scalar(
                select(t.ledger_accounts.c.id).where(t.ledger_accounts.c.system_code == code.value)
            )
            if value is None:
                raise NotFound(f"system account {code} missing")
            _system_cache[code.value] = UUID(str(value))
        return _system_cache[code.value]

    async def insert_hold(
        self,
        hold_id: UUID,
        ledger_account_id: UUID,
        transfer_id: UUID | None,
        amount_minor: int,
        expires_at: datetime,
        now: datetime,
    ) -> None:
        await self._s.execute(
            t.holds.insert().values(
                id=hold_id,
                ledger_account_id=ledger_account_id,
                transfer_id=transfer_id,
                amount_minor=amount_minor,
                status="ACTIVE",
                expires_at=expires_at,
                created_at=now,
                updated_at=now,
            )
        )

    async def lock_hold(self, hold_id: UUID) -> Any:
        return (
            await self._s.execute(select(t.holds).where(t.holds.c.id == hold_id).with_for_update())
        ).first()

    async def set_hold_status(self, hold_id: UUID, status: str, now: datetime) -> None:
        await self._s.execute(
            update(t.holds).where(t.holds.c.id == hold_id).values(status=status, updated_at=now)
        )


def clear_system_cache() -> None:
    """Tests recreate databases; cached system-account ids must not leak between them."""
    _system_cache.clear()


SqlTx.register("ledger", SqlLedgerRepository)
