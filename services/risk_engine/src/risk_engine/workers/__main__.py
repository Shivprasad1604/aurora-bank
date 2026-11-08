"""risk_engine workers: `python -m risk_engine.workers [consumers|outbox-relay|jobs|all|drift]`.

`drift` runs the drift report once and exits (nightly CI, operators); the others run forever.
"""

from __future__ import annotations

import asyncio
import socket
import sys

from pbip_common.logging import configure_logging
from pbip_common.metrics import start_worker_metrics
from pbip_common.outbox import OutboxRelay, run_relay_forever

from risk_engine import __version__
from risk_engine.bootstrap import Container, build_container
from risk_engine.infrastructure import tables as t
from risk_engine.settings import get_settings
from risk_engine.workers.consumers import consumers


async def run_consumers(c: Container) -> None:
    await asyncio.gather(*(h.run_forever() for h in consumers(c, socket.gethostname())))


async def run_relay(c: Container) -> None:
    await run_relay_forever(OutboxRelay(t.outbox, c.sessionmaker, c.redis, c.clock, "risk_engine"))


async def run_jobs(c: Container) -> None:
    """Model hot reload for async scoring + nightly drift report."""
    from risk_engine.bootstrap import poll_models
    from risk_engine.infrastructure.drift import run_drift

    async def drift_daily() -> None:
        while True:
            await asyncio.sleep(24 * 3600)
            await run_drift(c.gov_store, c.models.champion_model, c.clock)

    await asyncio.gather(poll_models(c), drift_daily())


async def run_drift_once(c: Container) -> None:
    """Load the current models, compute the drift report once (PSI per feature and score)."""
    from risk_engine.infrastructure.drift import run_drift

    await c.governance.reload()
    await run_drift(c.gov_store, c.models.champion_model, c.clock)


async def main(cmd: str) -> None:
    configure_logging(f"risk_engine-{cmd}", __version__, get_settings().log_level)
    if cmd != "drift":
        start_worker_metrics()
    c = build_container(get_settings())
    try:
        jobs = {
            "consumers": [run_consumers],
            "outbox-relay": [run_relay],
            "jobs": [run_jobs],
            "all": [run_consumers, run_relay, run_jobs],
            "drift": [run_drift_once],
        }[cmd]
        await asyncio.gather(*(j(c) for j in jobs))
    finally:
        await c.close()


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "all"
    if command not in ("consumers", "outbox-relay", "jobs", "all", "drift"):
        raise SystemExit(f"unknown command {command}")
    asyncio.run(main(command))
