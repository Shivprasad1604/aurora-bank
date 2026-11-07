"""intelligence workers: `python -m intelligence.workers [consumers|outbox-relay|jobs|all]`."""

from __future__ import annotations

import asyncio
import socket
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import structlog
from pbip_common.logging import configure_logging
from pbip_common.metrics import start_worker_metrics
from pbip_common.outbox import OutboxRelay, run_relay_forever

from intelligence import __version__
from intelligence.bootstrap import Container, build_container
from intelligence.infrastructure.repo import OUTBOX
from intelligence.settings import get_settings
from intelligence.workers.consumers import consumers

log = structlog.get_logger(__name__)
NIGHTLY_UTC_HOUR = 20  # 01:30 IST


async def run_consumers(c: Container) -> None:
    await asyncio.gather(*(h.run_forever() for h in consumers(c, socket.gethostname())))


async def run_relay(c: Container) -> None:
    await run_relay_forever(OutboxRelay(OUTBOX, c.sessionmaker, c.redis, c.clock, "intelligence"))


async def _every(seconds: float, fn: Callable[[], Awaitable[object]], name: str) -> None:
    while True:
        try:
            await fn()
        except Exception:
            log.exception("job_failed", job=name)
        await asyncio.sleep(seconds)


async def _nightly(c: Container) -> None:
    while True:
        now = datetime.now(UTC)
        nxt = now.replace(hour=NIGHTLY_UTC_HOUR, minute=30, second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        await asyncio.sleep((nxt - now).total_seconds())
        try:
            log.info("nightly_done", **await c.analytics.nightly())
        except Exception:
            log.exception("job_failed", job="nightly")


async def run_jobs(c: Container) -> None:
    await asyncio.gather(
        _every(30, c.analytics.refresh_dirty, "refresh_dirty"),
        _every(3600, c.analytics.purge, "purge_withdrawn"),
        _every(
            6 * 3600, lambda: c.assistant_store.purge_expired(c.clock.now()), "assistant_retention"
        ),
        _nightly(c),
    )


async def main(cmd: str) -> None:
    configure_logging(f"intelligence-{cmd}", __version__, get_settings().log_level)
    start_worker_metrics()
    c = build_container(get_settings())
    try:
        if cmd == "nightly":  # one-off run (make seed, demos)
            log.info("nightly_done", **await c.analytics.nightly())
            return
        jobs = {
            "consumers": [run_consumers],
            "outbox-relay": [run_relay],
            "jobs": [run_jobs],
            "all": [run_consumers, run_relay, run_jobs],
        }[cmd]
        await asyncio.gather(*(j(c) for j in jobs))
    finally:
        await c.close()


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "all"
    if command not in ("consumers", "outbox-relay", "jobs", "all", "nightly"):
        raise SystemExit(f"unknown command {command}")
    asyncio.run(main(command))
