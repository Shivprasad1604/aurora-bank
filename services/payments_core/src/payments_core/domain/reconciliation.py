"""Reconciliation result model and port."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID


@dataclass(slots=True)
class ReconciliationReport:
    journals_checked: int = 0
    unbalanced_journals: list[str] = field(default_factory=list)
    balance_mismatches: list[dict[str, Any]] = field(default_factory=list)
    negative_balances: list[str] = field(default_factory=list)
    expired_holds: int = 0
    settlement_mismatches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def breaks(self) -> int:
        return (
            len(self.unbalanced_journals)
            + len(self.balance_mismatches)
            + len(self.negative_balances)
            + len(self.settlement_mismatches)
        )

    def details(self) -> dict[str, Any]:
        return {
            "unbalanced_journals": self.unbalanced_journals[:100],
            "balance_mismatches": self.balance_mismatches[:100],
            "negative_balances": self.negative_balances[:100],
            "expired_holds": self.expired_holds,
            "settlement_mismatches": self.settlement_mismatches[:100],
        }


class ReconciliationRepository(Protocol):
    async def count_journals(self) -> int: ...

    async def unbalanced_journals(self) -> list[str]: ...

    async def balance_mismatches(self) -> list[dict[str, Any]]: ...

    async def negative_customer_balances(self) -> list[str]: ...

    async def stale_holds(self, now: datetime) -> list[UUID]: ...

    async def settlement_mismatches(self) -> list[dict[str, Any]]: ...

    async def save_run(
        self, run_id: UUID, run_at: datetime, report: ReconciliationReport
    ) -> None: ...
