"""Composition root: wires infrastructure implementations into application services."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import redis.asyncio as aioredis
from pbip_common.auth import JwksCache, JwtValidator
from pbip_common.clock import Clock, SystemClock
from pbip_common.crypto import EnvelopeCipher
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from payments_core.application.accounts.service import AccountsService
from payments_core.application.audit.service import AuditService
from payments_core.application.ledger.service import HoldService, LedgerService
from payments_core.application.reconciliation.service import ReconciliationService

# Importing the infrastructure modules registers their repositories on SqlTx.
from payments_core.infrastructure import (  # noqa: F401
    accounts_repository,
    audit_repository,
    ledger_repository,
    onboarding_repository,
    reconciliation_repository,
    sinks,
)
from payments_core.infrastructure.db import SqlUnitOfWork, make_engine, make_sessionmaker
from payments_core.settings import PaymentsSettings


@dataclass
class Container:
    settings: PaymentsSettings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    clock: Clock
    redis: Any
    validator: JwtValidator
    cipher: EnvelopeCipher
    uow: SqlUnitOfWork
    ledger: LedgerService
    holds: HoldService
    accounts: AccountsService
    audit: AuditService
    reconciliation: ReconciliationService
    extras: dict[str, Any] = field(default_factory=dict)

    async def close(self) -> None:
        await self.redis.aclose()
        await self.engine.dispose()


def build_container(
    settings: PaymentsSettings,
    *,
    clock: Clock | None = None,
    engine: AsyncEngine | None = None,
    redis: Any = None,
    validator: JwtValidator | None = None,
) -> Container:
    clock = clock or SystemClock()
    engine = engine or make_engine(
        settings.database_url, settings.db_pool_size, settings.db_max_overflow
    )
    sm = make_sessionmaker(engine)
    cipher = EnvelopeCipher.from_b64(settings.master_key_b64.get_secret_value())
    uow = SqlUnitOfWork(sm, clock, {"settings": settings, "cipher": cipher})
    ledger = LedgerService()
    holds = HoldService(ledger)
    validator = validator or JwtValidator(
        JwksCache(settings.oidc_jwks_url), settings.oidc_issuer, settings.oidc_audience
    )
    return Container(
        settings=settings,
        engine=engine,
        sessionmaker=sm,
        clock=clock,
        redis=redis or aioredis.from_url(settings.redis_url),
        validator=validator,
        cipher=cipher,
        uow=uow,
        ledger=ledger,
        holds=holds,
        accounts=AccountsService(uow),
        audit=AuditService(uow),
        reconciliation=ReconciliationService(uow, holds),
    )
