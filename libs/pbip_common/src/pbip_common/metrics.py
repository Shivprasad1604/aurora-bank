"""Prometheus RED metrics middleware and `/metrics` endpoint."""

from __future__ import annotations

import os
import time
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
    multiprocess,
    start_http_server,
)
from starlette.routing import Match

HTTP_REQUESTS = Counter(
    "http_requests_total", "HTTP requests", ["service", "method", "route", "status"]
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency",
    ["service", "method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.15, 0.25, 0.5, 0.8, 1, 2, 5, 10),
)


def _route_template(request: Request) -> str:
    """Label by route template, never the raw path: bounded cardinality and no ids in labels.

    Routing records the matched route in the (shared) scope, which is the only reliable source
    for routes on included routers; scanning `app.router.routes` only sees top-level routes.
    """
    matched = request.scope.get("route")
    path = getattr(matched, "path_format", None) or getattr(matched, "path", None)
    if path:
        return str(path)
    for route in request.app.router.routes:
        match, _ = route.matches(request.scope)
        if match == Match.FULL and getattr(route, "path", None):
            return str(route.path)
    return "unmatched"


def install_metrics(app: FastAPI, service: str) -> None:
    """Add RED middleware and a `/metrics` route."""

    @app.middleware("http")
    async def _red(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        start = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = _route_template(request)
            HTTP_REQUESTS.labels(service, request.method, route, str(status)).inc()
            HTTP_LATENCY.labels(service, request.method, route).observe(time.perf_counter() - start)

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        return Response(metrics_payload(), media_type=CONTENT_TYPE_LATEST)


def metrics_payload() -> bytes:
    """Exposition for this process, or for every gunicorn worker in multiprocess mode.

    Under gunicorn each request lands on one of several workers; without aggregation a scrape
    would see only that worker's counters. `PROMETHEUS_MULTIPROC_DIR` (a per-container tmpfs)
    switches prometheus_client to shared files that this collector merges.
    """
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)  # type: ignore[no-untyped-call]
        return generate_latest(registry)
    return generate_latest()


def start_worker_metrics() -> None:
    """Serve `/metrics` from a background worker process (outbox relay, consumers, jobs).

    Port from `WORKER_METRICS_PORT` (default 9100); `0` disables it (tests, one-off commands).
    """
    port = int(os.environ.get("WORKER_METRICS_PORT", "9100"))
    if port:
        start_http_server(port)
