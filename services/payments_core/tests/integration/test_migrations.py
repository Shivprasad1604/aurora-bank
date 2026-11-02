"""Migrations go up, down and up again on a fresh database, and match the query-side tables."""

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from payments_core.infrastructure.tables import metadata
from pbip_common.testing import MIGRATOR_PASSWORD, asyncpg_url, bootstrap_sql
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.integration
SERVICE_DIR = Path(__file__).resolve().parents[2]


def _cfg() -> Config:
    cfg = Config(str(SERVICE_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(SERVICE_DIR / "migrations"))
    return cfg


async def _columns(url: str) -> dict[str, set[str]]:
    eng = create_async_engine(url)
    async with eng.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT table_schema || '.' || table_name, column_name "
                    "FROM information_schema.columns "
                    "WHERE table_schema IN ('payments', 'audit', 'network', 'fraud_ops')"
                )
            )
        ).all()
    await eng.dispose()
    out: dict[str, set[str]] = {}
    for table, col in rows:
        out.setdefault(table, set()).add(col)
    return out


def test_up_down_up_and_schema_matches_metadata(pg: Any) -> None:
    async def fresh_db() -> None:
        eng = create_async_engine(pg.admin_url, isolation_level="AUTOCOMMIT")
        async with eng.connect() as conn:
            await conn.execute(text("DROP DATABASE IF EXISTS migcheck"))
            await conn.execute(text("CREATE DATABASE migcheck"))
        await eng.dispose()
        eng = create_async_engine(
            pg.admin_url.rsplit("/", 1)[0] + "/migcheck", isolation_level="AUTOCOMMIT"
        )
        async with eng.connect() as conn:
            for stmt in bootstrap_sql("migcheck"):
                if not stmt.startswith("CREATE ROLE"):
                    await conn.execute(text(stmt))
        await eng.dispose()

    asyncio.run(fresh_db())
    url = asyncpg_url("pbip_migrator", MIGRATOR_PASSWORD, pg.host, pg.port, "migcheck")
    previous = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = url
    try:
        command.upgrade(_cfg(), "head")
        command.downgrade(_cfg(), "base")
        command.upgrade(_cfg(), "head")
    finally:
        if previous is not None:
            os.environ["MIGRATION_DATABASE_URL"] = previous

    db_cols = asyncio.run(_columns(url))
    for table in metadata.tables.values():
        key = f"{table.schema}.{table.name}"
        assert key in db_cols, f"{key} missing from migrations"
        assert {c.name for c in table.columns} == db_cols[key], f"{key} columns differ"
