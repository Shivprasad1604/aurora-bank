"""FastAPI app factory pieces shared by every service: trace ids, health, errors, metrics."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Request, Response

from pbip_common.http_errors import install_error_handlers
from pbip_common.ids import uuid7
from pbip_common.metrics import install_metrics

ReadyCheck = Callable[[], Awaitable[bool]]


def create_app(
    service: str, version: str, ready_checks: dict[str, ReadyCheck] | None = None, **kwargs: object
) -> FastAPI:
    """Create a FastAPI app with trace-id propagation, health endpoints, errors and metrics."""
    app = FastAPI(title=service, version=version, **kwargs)  # type: ignore[arg-type]
    checks = ready_checks or {}

    @app.middleware("http")
    async def _trace(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        trace_id = request.headers.get("x-trace-id") or uuid7().hex
        request.state.trace_id = trace_id
        structlog.contextvars.bind_contextvars(trace_id=trace_id, path=request.url.path)
        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.unbind_contextvars("trace_id", "path")
        response.headers["x-trace-id"] = trace_id
        return response

    @app.get("/health/live", include_in_schema=False)
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    async def ready(response: Response) -> dict[str, object]:
        results: dict[str, bool] = {}
        for name, check in checks.items():
            try:
                results[name] = await check()
            except Exception:
                results[name] = False
        ok = all(results.values())
        response.status_code = 200 if ok else 503
        return {"status": "ok" if ok else "degraded", "checks": results}

    install_error_handlers(app)
    install_metrics(app, service)
    return app
