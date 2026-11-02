"""Fixtures: a real Postgres (testcontainers) migrated with Alembic, app role connections,
fakeredis, a token issuer and helpers to open funded customer accounts."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import fakeredis.aioredis
import httpx
import pytest
from alembic import command
from alembic.config import Config
from payments_core.application.ledger.service import (
    Direction,
    JournalDraft,
    JournalType,
    Posting,
    SystemAccount,
)
from payments_core.bootstrap import Container, build_container
from payments_core.domain.gateways import NetworkPaymentStatus
from payments_core.infrastructure.gateways import FakeRiskClient, NullMailer
from payments_core.infrastructure.ledger_repository import clear_system_cache
from payments_core.main import build_app
from payments_core.settings import PaymentsSettings
from pbip_common.clock import FixedClock
from pbip_common.ids import uuid7
from pbip_common.money import Money
from pbip_common.testing import (
    APP_PASSWORD,
    MIGRATOR_PASSWORD,
    PG_IMAGE,
    TokenIssuer,
    asyncpg_url,
    bootstrap_sql,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testcontainers.postgres import PostgresContainer

SERVICE_DIR = Path(__file__).resolve().parents[1]
TRUNCATE = (
    "TRUNCATE fraud_ops.case_events, fraud_ops.case_actions, fraud_ops.approval_requests, "
    "fraud_ops.alerts, fraud_ops.cases, fraud_ops.fraud_labels, fraud_ops.payee_reputation, "
    "fraud_ops.staff_ref, fraud_ops.processed_events, "
    "payments.transfer_events, payments.transfers, payments.auth_challenges, "
    "payments.payees, network.network_payments, network.external_accounts, "
    "payments.journal_entries, payments.journals, payments.holds, "
    "payments.idempotency_records, payments.notifications, payments.outbox, "
    "payments.processed_events, payments.reconciliation_runs, audit.audit_events CASCADE"
)


@dataclass
class Db:
    host: str
    port: int
    dbname: str
    admin_url: str
    app_url: str
    migrator_url: str


@pytest.fixture(scope="session")
def pg() -> Iterator[Db]:
    pgc = PostgresContainer(
        PG_IMAGE, username="pbip_admin", password="admin-test-pw", dbname="pbip", driver=None
    )
    pgc.with_command("postgres -c max_connections=300 -c fsync=off")
    with pgc as c:
        host, port = c.get_container_host_ip(), int(c.get_exposed_port(5432))
        db = Db(
            host,
            port,
            "pbip",
            asyncpg_url("pbip_admin", "admin-test-pw", host, port, "pbip"),
            asyncpg_url("pbip_app", APP_PASSWORD, host, port, "pbip"),
            asyncpg_url("pbip_migrator", MIGRATOR_PASSWORD, host, port, "pbip"),
        )

        async def init() -> None:
            eng = create_async_engine(db.admin_url, isolation_level="AUTOCOMMIT")
            async with eng.connect() as conn:
                for stmt in bootstrap_sql("pbip"):
                    await conn.execute(text(stmt))
            await eng.dispose()

        asyncio.run(init())
        os.environ["MIGRATION_DATABASE_URL"] = db.migrator_url
        cfg = Config(str(SERVICE_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(SERVICE_DIR / "migrations"))
        command.upgrade(cfg, "head")
        yield db


@pytest.fixture(scope="session")
def issuer() -> TokenIssuer:
    return TokenIssuer()


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(datetime(2026, 11, 2, 6, 0, tzinfo=UTC))


@pytest.fixture
async def admin_engine(pg: Db) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(pg.admin_url, isolation_level="AUTOCOMMIT")
    yield eng
    await eng.dispose()


@pytest.fixture
async def container(
    pg: Db, clock: FixedClock, issuer: TokenIssuer, admin_engine: AsyncEngine
) -> AsyncIterator[Container]:
    async with admin_engine.connect() as conn:
        await conn.execute(text(TRUNCATE))
        await conn.execute(
            text(
                "DELETE FROM payments.balances b USING payments.ledger_accounts l "
                "WHERE b.ledger_account_id = l.id AND l.kind = 'CUSTOMER'"
            )
        )
        await conn.execute(text("DELETE FROM payments.ledger_accounts WHERE kind = 'CUSTOMER'"))
        for tbl in ("accounts", "customer_profile", "customers_ref"):
            await conn.execute(text(f"DELETE FROM payments.{tbl}"))
        await conn.execute(
            text("UPDATE payments.balances SET ledger_minor = 0, available_minor = 0")
        )
    clear_system_cache()
    settings = PaymentsSettings(database_url=pg.app_url, env="test")
    engine = create_async_engine(pg.app_url, pool_size=60, max_overflow=60)
    network = DirectNetwork()
    c = build_container(
        settings,
        clock=clock,
        engine=engine,
        redis=fakeredis.aioredis.FakeRedis(),
        validator=issuer.validator(),
        risk=FakeRiskClient(),
        network=network,
        mailer=NullMailer(),
    )
    network.net = c.extras["mock_network"]
    yield c
    await c.close()


class DirectNetwork:
    """NetworkGateway adapter that calls the in-process MockNetwork (no HTTP hop)."""

    net: Any = None
    callback_url = "http://pc/v1/internal/network/callbacks"

    async def name_lookup(self, bank_code: str, account_number: str) -> str | None:
        name: str | None = await self.net.name_lookup(bank_code, account_number)
        return name

    async def submit(
        self,
        originator_ref: str,
        amount_minor: int,
        currency: str,
        bank_code: str,
        account_number: str,
    ) -> str:
        r = await self.net.submit(
            originator_ref, amount_minor, bank_code, account_number, self.callback_url
        )
        return str(r["network_ref"])

    async def status(self, network_ref: str) -> NetworkPaymentStatus | None:
        r = await self.net.get(network_ref)
        if r is None:
            return None
        return NetworkPaymentStatus(r["network_ref"], r["status"], r["reject_reason"])


@pytest.fixture
def risk(container: Container) -> FakeRiskClient:
    r: FakeRiskClient = container.transfers._risk  # type: ignore[assignment]
    return r


@pytest.fixture
async def client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = build_app(container)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://pc") as cl:
            # The mock network delivers its HMAC-signed callbacks into this same app.
            container.extras["mock_network"]._http = cl
            yield cl


@dataclass
class OpenedAccount:
    customer_id: UUID
    account_id: UUID
    ledger_account_id: UUID
    account_number: str


_counter = iter(range(10**6))


async def open_account(
    c: Container,
    balance_minor: int = 0,
    *,
    customer_id: UUID | None = None,
    name: str = "Test Customer",
) -> OpenedAccount:
    """Create a customer (unless given) and an account, funded via a SEED_FUNDING journal."""
    n = next(_counter)
    number = f"5021{n:08d}"
    account_id = uuid7()
    async with c.uow() as tx:
        onboarding: Any = tx.repo("onboarding")
        if customer_id is None:
            customer_id = uuid7()
            await onboarding.create_customer(
                customer_id,
                str(customer_id),
                name,
                email=f"user{n}@example.com",
                phone="9876543210",
            )
        ledger_id = await onboarding.create_account(
            account_id, customer_id, number, "SAVINGS", c.clock.now()
        )
        if balance_minor:
            seed = await tx.ledger.system_account(SystemAccount.SEED_FUNDING)
            await c.ledger.post(
                tx,
                JournalDraft(
                    JournalType.SEED,
                    (
                        Posting(seed, Direction.DR, Money(balance_minor)),
                        Posting(ledger_id, Direction.CR, Money(balance_minor)),
                    ),
                    "Opening balance",
                    "seed",
                    channel="SEED",
                ),
            )
    return OpenedAccount(customer_id, account_id, ledger_id, number)


@pytest.fixture
def opener(container: Container) -> Any:
    async def _open(balance_minor: int = 0, **kw: Any) -> OpenedAccount:
        return await open_account(container, balance_minor, **kw)

    return _open
