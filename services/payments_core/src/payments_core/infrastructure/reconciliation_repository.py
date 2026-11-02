"""Reconciliation queries."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, text

from payments_core.domain.reconciliation import ReconciliationReport
from payments_core.infrastructure import tables as t
from payments_core.infrastructure.db import SqlTx


class SqlReconciliationRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session

    async def count_journals(self) -> int:
        return int(await self._s.scalar(select(func.count()).select_from(t.journals)) or 0)

    async def unbalanced_journals(self) -> list[str]:
        rows = await self._s.execute(
            text("""
            SELECT j.id::text FROM payments.journals j
            LEFT JOIN payments.journal_entries e ON e.journal_id = j.id
            GROUP BY j.id
            HAVING COALESCE(SUM(e.amount_minor) FILTER (WHERE e.direction = 'DR'), 0)
                <> COALESCE(SUM(e.amount_minor) FILTER (WHERE e.direction = 'CR'), 0)
                OR COUNT(e.id) < 2
        """)
        )
        return [r[0] for r in rows]

    async def balance_mismatches(self) -> list[dict[str, Any]]:
        # Customer accounts: CR increases, DR decreases. System accounts use the same sign.
        rows = await self._s.execute(
            text("""
            WITH sums AS (
              SELECT ledger_account_id,
                     SUM(CASE WHEN direction = 'CR' THEN amount_minor ELSE -amount_minor END) AS s
              FROM payments.journal_entries GROUP BY ledger_account_id
            )
            SELECT b.ledger_account_id::text, b.ledger_minor, COALESCE(s.s, 0) AS expected
            FROM payments.balances b LEFT JOIN sums s USING (ledger_account_id)
            WHERE b.ledger_minor <> COALESCE(s.s, 0)
        """)
        )
        return [
            {"ledger_account_id": r[0], "balance": int(r[1]), "entries_sum": int(r[2])}
            for r in rows
        ]

    async def negative_customer_balances(self) -> list[str]:
        rows = await self._s.execute(
            text(
                "SELECT ledger_account_id::text FROM payments.balances "
                "WHERE NOT allow_negative AND (ledger_minor < 0 OR available_minor < 0)"
            )
        )
        return [r[0] for r in rows]

    async def stale_holds(self, now: datetime) -> list[UUID]:
        rows = await self._s.execute(
            select(t.holds.c.id).where(t.holds.c.status == "ACTIVE", t.holds.c.expires_at < now)
        )
        return [r[0] for r in rows]

    async def settlement_mismatches(self) -> list[dict[str, Any]]:
        # Mock-network settlement vs transfer state; tables exist from Phase 2 onwards.
        exists = await self._s.scalar(text("SELECT to_regclass('network.network_payments')"))
        if exists is None:
            return []
        rows = await self._s.execute(
            text("""
            SELECT t.id::text, t.status, n.status FROM payments.transfers t
            JOIN network.network_payments n ON n.originator_ref = t.id::text
            WHERE (n.status = 'SETTLED' AND t.status IN ('REVERSED','CANCELLED'))
               OR (n.status = 'REJECTED' AND t.status = 'COMPLETED')
        """)
        )
        return [
            {"transfer_id": r[0], "transfer_status": r[1], "network_status": r[2]} for r in rows
        ]

    async def save_run(self, run_id: UUID, run_at: datetime, report: ReconciliationReport) -> None:
        await self._s.execute(
            t.reconciliation_runs.insert().values(
                id=run_id,
                run_at=run_at,
                journals_checked=report.journals_checked,
                breaks_found=report.breaks,
                details=report.details(),
            )
        )


SqlTx.register("reconciliation", SqlReconciliationRepository)
