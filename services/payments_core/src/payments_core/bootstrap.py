"""Composition root: wires infrastructure implementations into application services."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx
import redis.asyncio as aioredis
from pbip_common.auth import JwksCache, JwtValidator
from pbip_common.clock import Clock, SystemClock
from pbip_common.crypto import EnvelopeCipher
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from payments_core.application.accounts.service import AccountsService
from payments_core.application.audit.service import AuditService
from payments_core.application.auth_challenges.service import ChallengeService
from payments_core.application.fraud_ops.service import FraudOpsService
from payments_core.application.idempotency.service import IdempotencyService
from payments_core.application.ledger.service import HoldService, LedgerService
from payments_core.application.notifications.service import NotificationsService
from payments_core.application.payees.service import PayeesService
from payments_core.application.reconciliation.service import ReconciliationService
from payments_core.application.transfers.service import TransfersService

# Importing the infrastructure modules registers their repositories on SqlTx.
from payments_core.infrastructure import (  # noqa: F401
    accounts_repository,
    audit_repository,
    fraud_ops_repository,
    ledger_repository,
    onboarding_repository,
    payments_repositories,
    reconciliation_repository,
    sinks,
)
from payments_core.infrastructure.db import SqlUnitOfWork, make_engine, make_sessionmaker
from payments_core.infrastructure.gateways import (
    FakeRiskClient,
    HttpNetworkGateway,
    NullDevOtpInbox,
    RedisDevOtpInbox,
    RedisStatusPublisher,
    ServiceTokenProvider,
    SmtpMailer,
)
from payments_core.infrastructure.risk_client import HttpRiskClient
from payments_core.mock_network.network import MockNetwork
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
    notifications: NotificationsService
    challenges: ChallengeService
    idempotency: IdempotencyService
    payees: PayeesService
    transfers: TransfersService
    fraud_ops: FraudOpsService
    http: httpx.AsyncClient
    dev_inbox: Any
    extras: dict[str, Any] = field(default_factory=dict)

    async def close(self) -> None:
        await self.http.aclose()
        await self.redis.aclose()
        await self.engine.dispose()


def build_container(
    settings: PaymentsSettings,
    *,
    clock: Clock | None = None,
    engine: AsyncEngine | None = None,
    redis: Any = None,
    validator: JwtValidator | None = None,
    risk: Any = None,
    network: Any = None,
    mailer: Any = None,
    http: httpx.AsyncClient | None = None,
) -> Container:
    clock = clock or SystemClock()
    engine = engine or make_engine(
        settings.database_url, settings.db_pool_size, settings.db_max_overflow
    )
    sm = make_sessionmaker(engine)
    redis = redis or aioredis.from_url(settings.redis_url)
    http = http or httpx.AsyncClient(timeout=10)
    cipher = EnvelopeCipher.from_b64(settings.master_key_b64.get_secret_value())
    hmac_key = settings.hmac_key.get_secret_value().encode()
    uow = SqlUnitOfWork(sm, clock, {"settings": settings, "cipher": cipher})
    ledger = LedgerService()
    holds = HoldService(ledger)
    validator = validator or JwtValidator(
        JwksCache(settings.oidc_jwks_url), settings.oidc_issuer, settings.oidc_audience
    )
    token = ServiceTokenProvider(
        http,
        settings.oidc_token_url,
        settings.worker_client_id,
        settings.worker_client_secret.get_secret_value(),
    )
    network = network or HttpNetworkGateway(
        settings.mock_network_url,
        http,
        token,
        f"{settings.public_callback_base}/v1/internal/network/callbacks",
    )
    dev_inbox = RedisDevOtpInbox(redis) if settings.env in ("dev", "test") else NullDevOtpInbox()
    notifications = NotificationsService(
        mailer or SmtpMailer(settings.smtp_host, settings.smtp_port, settings.smtp_from)
    )
    challenges = ChallengeService(
        settings.otp_pepper.get_secret_value().encode(), notifications, dev_inbox
    )
    accounts = AccountsService(uow)
    payees = PayeesService(
        uow, accounts, challenges, notifications, network, redis, cipher, hmac_key
    )
    transfers = TransfersService(
        uow,
        accounts,
        payees,
        challenges,
        notifications,
        ledger,
        holds,
        risk or _risk_client(settings, http, token),
        network,
        RedisStatusPublisher(redis),
    )
    c = Container(
        settings=settings,
        engine=engine,
        sessionmaker=sm,
        clock=clock,
        redis=redis,
        validator=validator,
        cipher=cipher,
        uow=uow,
        ledger=ledger,
        holds=holds,
        accounts=accounts,
        audit=AuditService(uow),
        reconciliation=ReconciliationService(uow, holds),
        notifications=notifications,
        challenges=challenges,
        idempotency=IdempotencyService(uow, redis),
        payees=payees,
        transfers=transfers,
        fraud_ops=FraudOpsService(uow, accounts, transfers, ledger, notifications),
        http=http,
        dev_inbox=dev_inbox,
    )
    c.extras["mock_network"] = MockNetwork(
        sm,
        redis,
        clock,
        cipher,
        hmac_key,
        settings.network_callback_secret.get_secret_value().encode(),
        http,
    )
    c.extras["service_token"] = token
    return c


def _risk_client(settings: PaymentsSettings, http: httpx.AsyncClient, token: Any) -> Any:
    if settings.risk_client == "fake":
        return FakeRiskClient()
    return HttpRiskClient(settings.risk_engine_url, http, token, settings.risk_timeout_ms)
