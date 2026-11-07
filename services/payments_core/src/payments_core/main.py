"""ASGI entry point: `uvicorn payments_core.main:app`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pbip_common.logging import configure_logging
from pbip_common.web import create_app

from payments_core import __version__
from payments_core.api import accounts, fraud_ops, ops_audit, payments
from payments_core.bootstrap import Container, build_container
from payments_core.infrastructure.db import db_ready
from payments_core.mock_network import router as mock_network_router
from payments_core.settings import get_settings


def build_app(container: Container | None = None) -> FastAPI:
    settings = container.settings if container else get_settings()
    state: dict[str, Container] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        c = container or build_container(settings)
        app.state.container = c
        state["c"] = c
        yield
        if container is None:
            await c.close()

    async def _db() -> bool:
        return await db_ready(state["c"].engine)

    async def _redis() -> bool:
        return bool(await state["c"].redis.ping())

    app = create_app("payments_core", __version__, {"db": _db, "redis": _redis}, lifespan=lifespan)
    app.include_router(accounts.router)
    app.include_router(accounts.internal)
    app.include_router(ops_audit.router)
    app.include_router(payments.router)
    app.include_router(fraud_ops.router)
    app.include_router(mock_network_router.router)
    return app


configure_logging("payments_core", __version__, get_settings().log_level)
app = build_app()
