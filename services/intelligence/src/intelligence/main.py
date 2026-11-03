"""ASGI entry point: `uvicorn intelligence.main:app`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pbip_common.logging import configure_logging
from pbip_common.web import create_app
from sqlalchemy import text

from intelligence import __version__
from intelligence.api import routes
from intelligence.assistant import api as assistant_api
from intelligence.bootstrap import Container, build_container
from intelligence.settings import get_settings


def build_app(container: Container | None = None) -> FastAPI:
    state: dict[str, Container] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        c = container or build_container(get_settings())
        app.state.container = c
        state["c"] = c
        yield
        if container is None:
            await c.close()

    async def _db() -> bool:
        async with state["c"].engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True

    async def _redis() -> bool:
        return bool(await state["c"].redis.ping())

    app = create_app("intelligence", __version__, {"db": _db, "redis": _redis}, lifespan=lifespan)
    app.include_router(assistant_api.router)
    app.include_router(routes.router)
    return app


configure_logging("intelligence", __version__, get_settings().log_level)
app = build_app()
