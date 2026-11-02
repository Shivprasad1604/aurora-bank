"""risk_engine fixtures: Postgres (testcontainers) migrated with Alembic, fakeredis, issuer."""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import fakeredis.aioredis
import httpx
import pytest
from alembic import command
from alembic.config import Config
from pbip_common.clock import FixedClock
from pbip_common.testing import (
    APP_PASSWORD,
    MIGRATOR_PASSWORD,
    PG_IMAGE,
    TokenIssuer,
    asyncpg_url,
    bootstrap_sql,
)
from risk_engine.bootstrap import Container, build_container
from risk_engine.main import build_app
from risk_engine.settings import RiskSettings
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.postgres import PostgresContainer

SERVICE_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def pg_urls() -> Iterator[dict[str, str]]:
    pgc = PostgresContainer(
        PG_IMAGE, username="pbip_admin", password="admin-test-pw", dbname="pbip", driver=None
    )
    pgc.with_command("postgres -c max_connections=200 -c fsync=off")
    with pgc as c:
        host, port = c.get_container_host_ip(), int(c.get_exposed_port(5432))
        urls = {
            "admin": asyncpg_url("pbip_admin", "admin-test-pw", host, port, "pbip"),
            "app": asyncpg_url("pbip_app", APP_PASSWORD, host, port, "pbip"),
            "migrator": asyncpg_url("pbip_migrator", MIGRATOR_PASSWORD, host, port, "pbip"),
        }

        async def init() -> None:
            eng = create_async_engine(urls["admin"], isolation_level="AUTOCOMMIT")
            async with eng.connect() as conn:
                for stmt in bootstrap_sql("pbip"):
                    await conn.execute(text(stmt))
            await eng.dispose()

        asyncio.run(init())
        os.environ["MIGRATION_DATABASE_URL"] = urls["migrator"]
        cfg = Config(str(SERVICE_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(SERVICE_DIR / "migrations"))
        command.upgrade(cfg, "head")
        yield urls


@pytest.fixture(scope="session")
def issuer() -> TokenIssuer:
    return TokenIssuer()


@pytest.fixture
async def container(pg_urls: dict[str, str], issuer: TokenIssuer) -> AsyncIterator[Container]:
    admin = create_async_engine(pg_urls["admin"], isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        await conn.execute(text("TRUNCATE risk.assessments, risk.outbox, risk.processed_events"))
    await admin.dispose()
    c = build_container(
        RiskSettings(database_url=pg_urls["app"], env="test"),
        clock=FixedClock(datetime(2026, 10, 28, tzinfo=UTC)),
        redis=fakeredis.aioredis.FakeRedis(),
        validator=issuer.validator(),
    )
    yield c
    await c.close()


@pytest.fixture
async def client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = build_app(container)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://re") as cl,
    ):
        yield cl


def svc(issuer: TokenIssuer, roles: tuple[str, ...] = ("SERVICE",)) -> dict[str, Any]:
    return issuer.headers(roles=roles)
