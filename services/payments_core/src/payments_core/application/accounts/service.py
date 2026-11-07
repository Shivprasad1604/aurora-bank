"""Accounts use cases: resolve the caller, list accounts, transaction history, CSV export."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from uuid import UUID

from pbip_common.auth import Principal, Role
from pbip_common.clock import format_display_date, to_ist
from pbip_common.errors import Forbidden, NotFound
from pbip_common.money import Money
from pbip_common.pagination import decode_cursor, encode_cursor

from payments_core.domain.accounts.model import (
    AccountView,
    CustomerRef,
    TransactionFilter,
    TransactionView,
)
from payments_core.domain.shared.tx import Tx, UnitOfWork

__all__ = ["AccountView", "AccountsService", "CustomerRef", "TransactionFilter", "TransactionView"]

CSV_MAX_ROWS = 5000


class AccountsService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    async def resolve_customer(self, tx: Tx, principal: Principal) -> CustomerRef:
        """Map the authenticated subject to a customer. Non-customers are forbidden."""
        principal.require(Role.CUSTOMER)
        customer = await tx.accounts.customer_by_sub(principal.subject)
        if customer is None:
            raise Forbidden("no customer profile for this login")
        return customer

    async def owned_account(self, tx: Tx, customer: CustomerRef, account_id: UUID) -> AccountView:
        """An account of this customer, else 404 (never reveal other customers' ids)."""
        account = await tx.accounts.get_account(customer.customer_id, account_id)
        if account is None:
            raise NotFound("account not found")
        return account

    async def financial_summary(self, principal: Principal, customer_id: UUID) -> dict[str, object]:
        """Internal read for other services (SERVICE token only): balances per account."""
        principal.require(Role.SERVICE)
        async with self._uow() as tx:
            if await tx.accounts.customer(customer_id) is None:
                raise NotFound("customer not found")
            accounts = await tx.accounts.list_accounts(customer_id)
        total = sum(a.available_minor for a in accounts)
        return {
            "customer_id": str(customer_id),
            "accounts": [
                {
                    "id": str(a.id),
                    "type": a.type,
                    "status": a.status,
                    "available": {"amount_minor": a.available_minor, "currency": "INR"},
                    "ledger": {"amount_minor": a.ledger_minor, "currency": "INR"},
                }
                for a in accounts
            ],
            "total_available": {"amount_minor": total, "currency": "INR"},
        }

    async def list_accounts(self, principal: Principal) -> list[AccountView]:
        async with self._uow() as tx:
            customer = await self.resolve_customer(tx, principal)
            return await tx.accounts.list_accounts(customer.customer_id)

    async def list_transactions(
        self,
        principal: Principal,
        account_id: UUID,
        flt: TransactionFilter,
        limit: int,
        cursor: str | None,
    ) -> tuple[list[TransactionView], str | None]:
        after = None
        if (c := decode_cursor(cursor)) is not None:
            after = (datetime.fromisoformat(c["t"]), UUID(c["i"]))
        async with self._uow() as tx:
            customer = await self.resolve_customer(tx, principal)
            account = await self.owned_account(tx, customer, account_id)
            rows = await tx.accounts.list_transactions(account, flt, limit + 1, after)
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            last = rows[-1]
            next_cursor = encode_cursor({"t": last.posted_at.isoformat(), "i": str(last.id)})
        return rows, next_cursor

    async def export_csv(
        self, principal: Principal, account_id: UUID, flt: TransactionFilter
    ) -> str:
        rows, _ = await self.list_transactions(principal, account_id, flt, CSV_MAX_ROWS, None)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(
            [
                "date",
                "time_ist",
                "description",
                "category",
                "direction",
                "amount_inr",
                "balance_after_inr",
                "reference_id",
            ]
        )
        for r in rows:
            local = to_ist(r.posted_at)
            w.writerow(
                [
                    format_display_date(r.posted_at),
                    local.strftime("%H:%M"),
                    _csv_safe(r.description),
                    r.category,
                    r.direction,
                    f"{Money(r.amount_minor, r.currency).to_major():.2f}",
                    f"{Money(r.balance_after_minor, r.currency).to_major():.2f}",
                    str(r.id),
                ]
            )
        return buf.getvalue()


def _csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection (OWASP CSV injection)."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value
