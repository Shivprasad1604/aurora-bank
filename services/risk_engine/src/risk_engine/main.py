"""ASGI entry point: `uvicorn risk_engine.main:app`."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from pbip_common.logging import configure_logging
from pbip_common.web import create_app
from sqlalchemy import text

from risk_engine import __version__
from risk_engine.api import governance, routes
from risk_engine.bootstrap import Container, build_container, poll_models
from risk_engine.settings import get_settings


async def _warm(c: Container) -> None:
    """Pay connection and cache costs before traffic arrives (cold-start tail latency)."""
    await asyncio.to_thread(c.validator.warm)
    await c.rules.active()
    await c.redis.ping()

    async def touch() -> None:
        async with c.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    await asyncio.gather(*(touch() for _ in range(5)))


log = structlog.get_logger(__name__)


def build_app(container: Container | None = None) -> FastAPI:
    state: dict[str, Container] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        c = container or build_container(get_settings())
        app.state.container = c
        state["c"] = c
        poller = None
        if container is None:
            await _warm(c)
            poller = asyncio.create_task(poll_models(c))
        yield
        if poller:
            poller.cancel()
        if container is None:
            await c.close()

    async def _db() -> bool:
        async with state["c"].engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True

    async def _redis() -> bool:
        return bool(await state["c"].redis.ping())

    app = create_app("risk_engine", __version__, {"db": _db, "redis": _redis}, lifespan=lifespan)
    app.include_router(routes.router)
    app.include_router(governance.router)
    return app


configure_logging("risk_engine", __version__, get_settings().log_level)
app = build_app()
