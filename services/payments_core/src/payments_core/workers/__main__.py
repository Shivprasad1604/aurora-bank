"""payments_core workers: `python -m payments_core.workers <command>`.

Commands: outbox-relay | audit-writer | scheduler | all
"""

from __future__ import annotations

import asyncio
import socket
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from pbip_common.events import Streams
from pbip_common.logging import configure_logging
from pbip_common.metrics import start_worker_metrics
from pbip_common.outbox import OutboxRelay, run_relay_forever
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from payments_core import __version__
from payments_core.bootstrap import Container, build_container
from payments_core.infrastructure import tables as t
from payments_core.settings import get_settings
from payments_core.workers.consumers import AlertRaiser, AuditWriter, ExternalPaymentSender

log = structlog.get_logger(__name__)
SCHEDULER_LOCK = 0x5343_4845_4455  # only one scheduler instance runs jobs


async def outbox_relay(c: Container) -> None:
    relay = OutboxRelay(t.outbox, c.sessionmaker, c.redis, c.clock, "payments_core")
    await run_relay_forever(relay)


async def audit_writer(c: Container) -> None:
    await AuditWriter(c, f"audit-{socket.gethostname()}").run_forever()


async def network_sender(c: Container) -> None:
    await ExternalPaymentSender(c, f"sender-{socket.gethostname()}").run_forever()


async def alert_raiser(c: Container) -> None:
    host = socket.gethostname()
    await asyncio.gather(
        AlertRaiser(c, Streams.TRANSFERS, f"alerts-{host}").run_forever(),
        AlertRaiser(c, Streams.ASSESSMENTS, f"alerts-{host}").run_forever(),
    )


async def network_settlement(c: Container) -> None:
    """The simulated external banks' own process: settles due payments, sends callbacks."""
    await _every(1.0, "network_settlement", c.extras["mock_network"].settle_due)


async def _every(seconds: float, name: str, job: Callable[[], Awaitable[object]]) -> None:
    while True:
        try:
            await job()
        except Exception:
            log.exception("scheduled_job_failed", job=name)
        await asyncio.sleep(seconds)


@asynccontextmanager
async def leader(engine: AsyncEngine, key: int, poll_s: float = 10.0) -> AsyncIterator[None]:
    """Hold a session-level advisory lock for as long as the block runs.

    The connection runs in AUTOCOMMIT: a session lock needs no transaction, and an open one
    held for hours would pin the xmin horizon so autovacuum could not clean any table.
    """
    async with engine.connect() as raw:
        conn = await raw.execution_options(isolation_level="AUTOCOMMIT")
        lock = text("SELECT pg_try_advisory_lock(:k)")
        # Polling a database lock held by another process; an asyncio.Event cannot observe it.
        while not await conn.scalar(lock, {"k": key}):  # noqa: ASYNC110
            await asyncio.sleep(poll_s)
        try:
            yield
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})


async def scheduler(c: Container) -> None:
    """Periodic jobs guarded by a session-level advisory lock (one active scheduler)."""
    async with leader(c.engine, SCHEDULER_LOCK):
        log.info("scheduler_leader_acquired")
        jobs = [
            _every(6 * 3600, "reconciliation", c.reconciliation.run),
            _every(60, "payee_activation", c.payees.activate_due),
            _every(5, "transfer_network_timeouts", c.transfers.expire_in_flight),
            _every(60, "alert_sla_check", c.fraud_ops.check_slas),
        ]
        jobs.extend(c.extras.get("scheduled_jobs", []))
        await asyncio.gather(*jobs)


async def reconcile_once(c: Container) -> None:
    """One reconciliation run for operators (`... workers reconcile`); exit 1 on any break."""
    result = await c.reconciliation.run()
    r = result.report
    sys.stdout.write(
        f"reconciliation {result.id}: journals={r.journals_checked} breaks={r.breaks} "
        f"unbalanced={len(r.unbalanced_journals)} mismatches={len(r.balance_mismatches)} "
        f"negative={len(r.negative_balances)} settlement={len(r.settlement_mismatches)} "
        f"expired_holds={r.expired_holds}\n"
    )
    if r.breaks:
        raise SystemExit(1)


COMMANDS: dict[str, Callable[[Container], Awaitable[None]]] = {
    "outbox-relay": outbox_relay,
    "audit-writer": audit_writer,
    "scheduler": scheduler,
    "network-sender": network_sender,
    "network-settlement": network_settlement,
    "alert-raiser": alert_raiser,
}
# Run once and exit (operators, the restore drill, the final checklist).
ONE_SHOT: dict[str, Callable[[Container], Awaitable[None]]] = {"reconcile": reconcile_once}


async def main(command: str) -> None:
    settings = get_settings()
    configure_logging(f"payments_core-{command}", __version__, settings.log_level)
    if command not in ONE_SHOT:
        start_worker_metrics()
    c = build_container(settings)
    try:
        if command in ONE_SHOT:
            await ONE_SHOT[command](c)
        elif command == "all":
            await asyncio.gather(*(fn(c) for fn in COMMANDS.values()))
        else:
            await COMMANDS[command](c)
    finally:
        await c.close()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    if cmd != "all" and cmd not in COMMANDS and cmd not in ONE_SHOT:
        choices = ", ".join([*COMMANDS, *ONE_SHOT])
        sys.stderr.write(f"unknown command {cmd!r}; choose from {choices} or all\n")
        raise SystemExit(2)
    asyncio.run(main(cmd))
