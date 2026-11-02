"""The unit-of-work port handed to application use cases."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from pbip_common.clock import Clock

from payments_core.domain.accounts.model import AccountsRepository
from payments_core.domain.ledger.ports import LedgerRepository
from payments_core.domain.shared.ports import AuditSink, EventSink


class Tx(Protocol):
    """One database transaction with repositories bound to it."""

    @property
    def clock(self) -> Clock: ...

    @property
    def ledger(self) -> LedgerRepository: ...

    @property
    def accounts(self) -> AccountsRepository: ...

    @property
    def events(self) -> EventSink: ...

    @property
    def audit(self) -> AuditSink: ...

    def after_commit(self, fn: Callable[[], Awaitable[None]]) -> None:
        """Schedule a side effect that must only happen if the transaction commits."""
        ...

    def repo(self, name: str) -> Any:
        """Module repositories registered by later modules (payees, transfers, fraud_ops…)."""
        ...


class UnitOfWork(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[Tx]: ...


AsyncTxIterator = AsyncIterator[Tx]
