"""The scheduler's leader lock must not hold a transaction open.

An "idle in transaction" connection pins the xmin horizon, so autovacuum cannot remove dead
tuples from any table and the whole database bloats while the leader lives. Found when risk
scoring tail latency degraded run after run on the live stack.
"""

from __future__ import annotations

import asyncio

from payments_core.workers.__main__ import leader
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

KEY = 9_000_001


async def test_leader_lock_holds_no_transaction(pg: object, admin_engine: AsyncEngine) -> None:
    eng = create_async_engine(
        pg.app_url,
        connect_args={  # type: ignore[attr-defined]
            "server_settings": {"application_name": "leader-test"}
        },
    )
    try:
        async with leader(eng, KEY, poll_s=0.05):
            async with admin_engine.connect() as conn:
                states = (
                    await conn.execute(
                        text(
                            "SELECT state, xact_start FROM pg_stat_activity "
                            "WHERE application_name = 'leader-test'"
                        )
                    )
                ).all()
                held = (
                    await conn.execute(
                        text(
                            "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' "
                            "AND objid = :k AND granted"
                        ),
                        {"k": KEY},
                    )
                ).scalar_one()
            assert states and all(s[0] == "idle" and s[1] is None for s in states), states
            assert held == 1

            # A second contender waits while the leader holds the lock.
            other = create_async_engine(pg.app_url)  # type: ignore[attr-defined]
            contender = asyncio.create_task(_acquire(other))
            await asyncio.sleep(0.3)
            assert not contender.done()
        # Leaving the block releases the lock, so the contender takes over.
        await asyncio.wait_for(contender, timeout=5)
        await other.dispose()
    finally:
        await eng.dispose()


async def _acquire(engine: AsyncEngine) -> None:
    async with leader(engine, KEY, poll_s=0.05):
        return
