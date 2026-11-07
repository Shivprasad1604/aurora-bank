"""Reconciliation job (nightly + on demand). Breaks raise a critical alert via the metric."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

import structlog
from pbip_common.auth import Principal, Role
from pbip_common.ids import uuid7
from prometheus_client import Counter, Gauge

from payments_core.application.ledger.service import HoldService
from payments_core.domain.reconciliation import ReconciliationReport, ReconciliationRepository
from payments_core.domain.shared.tx import Tx, UnitOfWork

log = structlog.get_logger(__name__)
BREAKS = Counter("reconciliation_breaks_total", "Reconciliation breaks found")
LAST_BREAKS = Gauge(
    "reconciliation_last_breaks",
    "Breaks found by the latest reconciliation run",
    multiprocess_mode="livemax",
)

__all__ = ["ReconciliationReport", "ReconciliationService", "RunResult"]


@dataclass(frozen=True, slots=True)
class RunResult:
    id: UUID
    run_at: datetime
    report: ReconciliationReport


class ReconciliationService:
    def __init__(self, uow: UnitOfWork, holds: HoldService) -> None:
        self._uow = uow
        self._holds = holds

    @staticmethod
    def _repo(tx: Tx) -> ReconciliationRepository:
        repo: ReconciliationRepository = tx.repo("reconciliation")
        return repo

    async def run(self, principal: Principal | None = None) -> RunResult:
        if principal is not None:
            principal.require(Role.SERVICE, Role.FRAUD_SUPERVISOR, Role.COMPLIANCE_OFFICER)
        report = ReconciliationReport()
        # Expire stale holds first, one transaction each, so a failure affects only that hold.
        async with self._uow() as tx:
            stale = await self._repo(tx).stale_holds(tx.clock.now())
        for hold_id in stale:
            async with self._uow() as tx:
                try:
                    await self._holds.release(tx, hold_id, status="EXPIRED")
                    report.expired_holds += 1
                except Exception:  # already released/captured concurrently
                    log.info("hold_expiry_skipped", hold_id=str(hold_id))
        async with self._uow() as tx:
            repo = self._repo(tx)
            report.journals_checked = await repo.count_journals()
            report.unbalanced_journals = await repo.unbalanced_journals()
            report.balance_mismatches = await repo.balance_mismatches()
            report.negative_balances = await repo.negative_customer_balances()
            report.settlement_mismatches = await repo.settlement_mismatches()
            run_id, run_at = uuid7(), tx.clock.now()
            await repo.save_run(run_id, run_at, report)
        if report.breaks:
            BREAKS.inc(report.breaks)
            log.error("reconciliation_breaks", breaks=report.breaks, details=report.details())
        LAST_BREAKS.set(report.breaks)
        return RunResult(run_id, run_at, report)
