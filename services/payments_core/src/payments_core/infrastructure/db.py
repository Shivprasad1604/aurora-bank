"""Engine, session factory and unit of work."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, ClassVar

import structlog
from pbip_common.clock import Clock
from pbip_common.outbox import OutboxWriter
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from payments_core.infrastructure import tables as t

log = structlog.get_logger(__name__)


def make_engine(url: str, pool_size: int = 20, max_overflow: int = 20) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        connect_args={"server_settings": {"application_name": "payments_core", "timezone": "UTC"}},
    )


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


RepoFactory = Callable[["SqlTx"], Any]


class SqlTx:
    """Concrete unit of work: a session in a transaction plus lazily built repositories."""

    _factories: ClassVar[dict[str, RepoFactory]] = {}

    def __init__(
        self, session: AsyncSession, clock: Clock, outbox: OutboxWriter, context: dict[str, Any]
    ) -> None:
        self.session = session
        self.clock = clock
        self.outbox = outbox
        self.context = context  # e.g. trace_id, settings, cipher
        self._repos: dict[str, Any] = {}
        self.after_commit_hooks: list[Callable[[], Awaitable[None]]] = []

    def after_commit(self, fn: Callable[[], Awaitable[None]]) -> None:
        """Run `fn` only if the transaction commits (emails, SSE pushes, dev OTP inbox)."""
        self.after_commit_hooks.append(fn)

    @classmethod
    def register(cls, name: str, factory: RepoFactory) -> None:
        cls._factories[name] = factory

    def repo(self, name: str) -> Any:
        if name not in self._repos:
            self._repos[name] = self._factories[name](self)
        return self._repos[name]

    @property
    def ledger(self) -> Any:
        return self.repo("ledger")

    @property
    def accounts(self) -> Any:
        return self.repo("accounts")

    @property
    def events(self) -> Any:
        return self.repo("events")

    @property
    def audit(self) -> Any:
        return self.repo("audit")


class SqlUnitOfWork:
    """`async with uow() as tx:` — commits on success, rolls back on exception."""

    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], clock: Clock, context: dict[str, Any]
    ) -> None:
        self._sm = sessionmaker
        self._clock = clock
        self._context = context
        self._outbox = OutboxWriter(t.outbox, "payments_core", clock)

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[SqlTx]:
        async with self._sm() as session:
            async with session.begin():
                tx = SqlTx(session, self._clock, self._outbox, self._context)
                yield tx
            for hook in tx.after_commit_hooks:
                try:
                    await hook()
                except Exception:
                    log.exception("after_commit_hook_failed")


async def db_ready(engine: AsyncEngine) -> bool:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    return True
