"""intelligence fixtures: Postgres (testcontainers) migrated with Alembic and seeded once with
the small generated dataset, fakeredis, token issuer."""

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
from intelligence.assistant.kb import HashingEmbedder
from intelligence.assistant.providers import FakeProvider
from intelligence.bootstrap import Container, build_container
from intelligence.main import build_app
from intelligence.seed import load
from intelligence.settings import IntelSettings
from pbip_common.clock import FixedClock
from pbip_common.testing import (
    APP_PASSWORD,
    MIGRATOR_PASSWORD,
    PG_IMAGE,
    TokenIssuer,
    asyncpg_url,
    bootstrap_sql,
)
from pbip_generator.core import GenConfig, Generator
from pbip_generator.io import to_frames, write_tables
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from testcontainers.postgres import PostgresContainer

SERVICE_DIR = Path(__file__).resolve().parents[1]
ROOT = SERVICE_DIR.parents[1]
HMAC_KEY = "test-hmac-key-0123456789abcdef"
NOW = datetime(2026, 11, 1, tzinfo=UTC)


@pytest.fixture(scope="session")
def dataset(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("intel-data")
    write_tables(to_frames(Generator(GenConfig(customers=300, months=4, seed=7)).run()), out)
    return out


@pytest.fixture(scope="session")
def pg_urls(dataset: Path) -> Iterator[dict[str, str]]:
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
            "raw_admin": f"postgresql://pbip_admin:admin-test-pw@{host}:{port}/pbip",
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
        asyncio.run(
            load(
                urls["raw_admin"],
                dataset,
                ROOT / "data/products/catalogue.yaml",
                HMAC_KEY.encode(),
                reset=True,
            )
        )
        yield urls


@pytest.fixture(scope="session")
def issuer() -> TokenIssuer:
    return TokenIssuer()


def make_container(
    urls: dict[str, str], issuer: TokenIssuer, redis: Any = None, provider: Any = None
) -> Container:
    settings = IntelSettings(
        database_url=urls["app"],
        env="test",
        hmac_key=HMAC_KEY,  # type: ignore[arg-type]
        kb_dir=str(ROOT / "data/kb"),
        evals_dir=str(ROOT / "data/evals"),
    )
    validator = issuer.validator()
    holder: dict[str, Any] = {}
    c = build_container(
        settings,
        clock=FixedClock(NOW),
        redis=redis or fakeredis.aioredis.FakeRedis(),
        validator=validator,
        provider=provider or FakeProvider(),
        embedder=HashingEmbedder(),
        core=CoreStub(validator, holder),
    )
    holder["store"] = c.store
    return c


class CoreStub:
    """Stands in for payments_core's read API: resolves the customer from the bearer token and
    returns only that customer's rows (other customers' data is unreachable)."""

    def __init__(self, validator: Any, holder: dict[str, Any]) -> None:
        self._validator = validator
        self._holder = holder
        self.calls: list[tuple[str, str]] = []
        self.unavailable = False

    async def _cid(self, token: str) -> Any:
        if self.unavailable:
            from intelligence.assistant.core_client import CoreUnavailable

            raise CoreUnavailable("down")
        sub = self._validator.validate(token).subject
        async with self._holder["store"].unit() as tx:
            row = await tx.customer_by_sub(sub)
        assert row is not None
        return row["customer_id"]

    async def accounts(self, token: str) -> list[dict[str, Any]]:
        from intelligence.assistant.evals import EvalCore

        self.calls.append(("accounts", token))
        return await EvalCore(
            self._holder["store"], await self._cid(token), NOW.isoformat()
        ).accounts(token)

    async def transactions(
        self, token: str, account_id: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        from intelligence.assistant.evals import EvalCore

        core = EvalCore(self._holder["store"], await self._cid(token), NOW.isoformat())
        return await core.transactions(token, account_id, params)

    async def alerts(self, token: str) -> list[dict[str, Any]]:
        from intelligence.assistant.evals import EvalCore

        return await EvalCore(
            self._holder["store"], await self._cid(token), NOW.isoformat()
        ).alerts(token)

    async def transfers(self, token: str, limit: int = 10) -> list[dict[str, Any]]:
        from intelligence.assistant.evals import EvalCore

        core = EvalCore(self._holder["store"], await self._cid(token), NOW.isoformat())
        return await core.transfers(token, limit)


@pytest.fixture(scope="session")
def nightly_done(pg_urls: dict[str, str], issuer: TokenIssuer) -> dict[str, Any]:
    async def run() -> dict[str, Any]:
        c = make_container(pg_urls, issuer)
        try:
            out = await c.analytics.nightly()
            out["kb"] = await c.reindex_kb()
            return out
        finally:
            await c.close()

    return asyncio.run(run())


@pytest.fixture
def container_factory(
    pg_urls: dict[str, str], issuer: TokenIssuer, nightly_done: dict[str, Any]
) -> Any:
    """Build a container with a custom provider (e.g. a SpyProvider)."""

    def make(provider: Any = None) -> Container:
        return make_container(pg_urls, issuer, provider=provider)

    return make


@pytest.fixture
async def container(
    pg_urls: dict[str, str], issuer: TokenIssuer, nightly_done: dict[str, Any]
) -> AsyncIterator[Container]:
    c = make_container(pg_urls, issuer)
    yield c
    await c.close()


@pytest.fixture
async def client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    app = build_app(container)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://in") as cl,
    ):
        yield cl


@pytest.fixture
async def admin(pg_urls: dict[str, str]) -> AsyncIterator[Any]:
    eng = create_async_engine(pg_urls["admin"], isolation_level="AUTOCOMMIT")
    async with eng.connect() as conn:
        yield conn
    await eng.dispose()
