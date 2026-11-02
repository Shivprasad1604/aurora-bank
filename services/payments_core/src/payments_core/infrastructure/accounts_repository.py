"""SQL implementation of the accounts port (accounts, balances, transaction history)."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import Select, and_, or_, select

from payments_core.domain.accounts.model import (
    AccountView,
    CustomerRef,
    TransactionFilter,
    TransactionView,
)
from payments_core.infrastructure import tables as t
from payments_core.infrastructure.db import SqlTx

IST = timedelta(hours=5, minutes=30)


def _account_query() -> Select[Any]:
    return (
        select(
            t.accounts.c.id,
            t.accounts.c.customer_id,
            t.accounts.c.type,
            t.accounts.c.nickname,
            t.accounts.c.last4,
            t.accounts.c.currency,
            t.accounts.c.status,
            t.ledger_accounts.c.id.label("ledger_account_id"),
            t.balances.c.ledger_minor,
            t.balances.c.available_minor,
        )
        .join(t.ledger_accounts, t.ledger_accounts.c.account_id == t.accounts.c.id)
        .join(t.balances, t.balances.c.ledger_account_id == t.ledger_accounts.c.id)
    )


def _to_account(r: Any) -> AccountView:
    return AccountView(
        r.id,
        r.customer_id,
        r.type,
        r.nickname,
        r.last4,
        r.currency,
        r.status,
        r.ledger_account_id,
        r.ledger_minor,
        r.available_minor,
    )


def _customer(r: Any) -> CustomerRef:
    return CustomerRef(r.customer_id, r.keycloak_sub, r.display_name, r.tier, r.outgoing_frozen)


class SqlAccountsRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session

    async def customer_by_sub(self, sub: str) -> CustomerRef | None:
        r = (
            await self._s.execute(
                select(t.customers_ref).where(t.customers_ref.c.keycloak_sub == sub)
            )
        ).first()
        return _customer(r) if r else None

    async def customer(self, customer_id: UUID) -> CustomerRef | None:
        r = (
            await self._s.execute(
                select(t.customers_ref).where(t.customers_ref.c.customer_id == customer_id)
            )
        ).first()
        return _customer(r) if r else None

    async def list_accounts(self, customer_id: UUID) -> list[AccountView]:
        rows = (
            await self._s.execute(
                _account_query()
                .where(t.accounts.c.customer_id == customer_id)
                .order_by(t.accounts.c.opened_at, t.accounts.c.id)
            )
        ).all()
        return [_to_account(r) for r in rows]

    async def get_account(self, customer_id: UUID, account_id: UUID) -> AccountView | None:
        r = (
            await self._s.execute(
                _account_query().where(
                    t.accounts.c.id == account_id, t.accounts.c.customer_id == customer_id
                )
            )
        ).first()
        return _to_account(r) if r else None

    async def list_transactions(
        self,
        account: AccountView,
        flt: TransactionFilter,
        limit: int,
        after: tuple[datetime, UUID] | None,
    ) -> list[TransactionView]:
        e, j = t.journal_entries, t.journals
        q = (
            select(
                e.c.id,
                e.c.direction,
                e.c.amount_minor,
                e.c.balance_after_minor,
                e.c.posted_at,
                j.c.narrative,
                j.c.merchant,
                j.c.merchant_code,
                j.c.channel,
                j.c.category,
                j.c.transfer_id,
                j.c.currency,
            )
            .join(j, j.c.id == e.c.journal_id)
            .where(e.c.ledger_account_id == account.ledger_account_id)
        )
        # Date filters are calendar days in IST (what the customer sees), converted to UTC.
        if flt.date_from:
            q = q.where(e.c.posted_at >= datetime.combine(flt.date_from, time.min, UTC) - IST)
        if flt.date_to:
            q = q.where(
                e.c.posted_at
                < datetime.combine(flt.date_to, time.min, UTC) - IST + timedelta(days=1)
            )
        if flt.direction:
            q = q.where(e.c.direction == flt.direction)
        if flt.category:
            q = q.where(j.c.category == flt.category)
        if flt.min_amount_minor is not None:
            q = q.where(e.c.amount_minor >= flt.min_amount_minor)
        if flt.max_amount_minor is not None:
            q = q.where(e.c.amount_minor <= flt.max_amount_minor)
        if flt.text:
            like = f"%{_escape_like(flt.text)}%"
            q = q.where(
                or_(j.c.narrative.ilike(like, escape="\\"), j.c.merchant.ilike(like, escape="\\"))
            )
        if after:
            ts, last_id = after
            q = q.where(or_(e.c.posted_at < ts, and_(e.c.posted_at == ts, e.c.id < last_id)))
        q = q.order_by(e.c.posted_at.desc(), e.c.id.desc()).limit(limit)
        rows = (await self._s.execute(q)).all()
        return [
            TransactionView(
                r.id,
                account.id,
                r.direction,
                r.amount_minor,
                r.currency,
                r.balance_after_minor,
                r.category,
                r.merchant or r.narrative,
                r.merchant_code,
                r.channel,
                r.transfer_id,
                r.posted_at,
            )
            for r in rows
        ]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


SqlTx.register("accounts", SqlAccountsRepository)
