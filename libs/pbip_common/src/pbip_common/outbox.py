"""Transactional outbox.

Events are inserted into `<schema>.outbox` in the same DB transaction as the state change,
so an event is published if and only if the change commits. A relay moves rows to Redis
Streams with `FOR UPDATE SKIP LOCKED`, which lets several relay replicas run safely.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

import structlog
from prometheus_client import Counter, Gauge
from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    delete,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from pbip_common.clock import Clock
from pbip_common.events import EventEnvelope, Subject

log = structlog.get_logger(__name__)

OUTBOX_PENDING = Gauge(
    "outbox_pending_total", "Unpublished outbox rows", ["service"], multiprocess_mode="livemax"
)
OUTBOX_LAG = Gauge(
    "outbox_lag_seconds",
    "Age of the oldest unpublished outbox row",
    ["service"],
    multiprocess_mode="livemax",
)
OUTBOX_PUBLISHED = Counter("outbox_published_total", "Outbox rows published", ["service"])

STREAM_MAXLEN = 1_000_000
PRUNE_AFTER = timedelta(hours=24)


def outbox_table(metadata: MetaData, schema: str) -> Table:
    """Outbox table definition for a service schema."""
    return Table(
        "outbox",
        metadata,
        Column("id", PGUUID(as_uuid=True), primary_key=True),
        Column("stream", String(100), nullable=False),
        Column("event_type", String(100), nullable=False),
        Column("payload", JSONB, nullable=False),
        Column("headers", JSONB, nullable=False, default=dict),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("published_at", DateTime(timezone=True), nullable=True),
        Column("attempts", Integer, nullable=False, default=0),
        schema=schema,
    )


def processed_events_table(metadata: MetaData, schema: str) -> Table:
    """Consumer de-duplication table: PK (event_id, consumer)."""
    return Table(
        "processed_events",
        metadata,
        Column("event_id", PGUUID(as_uuid=True), primary_key=True),
        Column("consumer", String(100), primary_key=True),
        Column("processed_at", DateTime(timezone=True), nullable=False),
        schema=schema,
    )


class OutboxWriter:
    """Writes envelopes into the outbox inside the caller's transaction."""

    def __init__(self, table: Table, producer: str, clock: Clock) -> None:
        self._table = table
        self._producer = producer
        self._clock = clock

    async def add(
        self,
        session: AsyncSession,
        stream: str,
        event_type: str,
        payload: dict[str, Any],
        *,
        customer_id: str | None = None,
        subject_id: str | None = None,
        trace_id: str | None = None,
        schema_version: int = 1,
    ) -> UUID:
        env = EventEnvelope(
            event_type=event_type,
            schema_version=schema_version,
            occurred_at=self._clock.now(),
            producer=self._producer,
            trace_id=trace_id,
            subject=Subject(customer_id=customer_id, subject_id=subject_id),
            payload=payload,
        )
        await session.execute(
            self._table.insert().values(
                id=env.event_id,
                stream=stream,
                event_type=event_type,
                payload=env.model_dump(mode="json"),
                headers={"trace_id": trace_id} if trace_id else {},
                created_at=env.occurred_at,
                attempts=0,
            )
        )
        return env.event_id


class StreamPublisher(Protocol):
    async def xadd(
        self, name: str, fields: dict[str, str], *, maxlen: int, approximate: bool
    ) -> Any: ...


class OutboxRelay:
    """Publishes pending outbox rows to Redis Streams."""

    def __init__(
        self,
        table: Table,
        sessionmaker: async_sessionmaker[AsyncSession],
        redis: Any,
        clock: Clock,
        service: str,
        batch_size: int = 500,
    ) -> None:
        self._t = table
        self._sm = sessionmaker
        self._redis = redis
        self._clock = clock
        self._service = service
        self._batch = batch_size

    async def run_once(self) -> int:
        """Publish one batch; returns rows published."""
        t = self._t
        async with self._sm() as session, session.begin():
            rows = (
                await session.execute(
                    select(t.c.id, t.c.stream, t.c.payload, t.c.created_at)
                    .where(t.c.published_at.is_(None))
                    .order_by(t.c.created_at, t.c.id)
                    .limit(self._batch)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            published: list[UUID] = []
            for row in rows:
                env = EventEnvelope.model_validate(row.payload)
                try:
                    await self._redis.xadd(
                        row.stream, env.to_stream_fields(), maxlen=STREAM_MAXLEN, approximate=True
                    )
                except Exception:
                    # Stop at the first failure so per-stream ordering is preserved.
                    log.warning("outbox_publish_failed", stream=row.stream, event_id=str(row.id))
                    await session.execute(
                        update(t).where(t.c.id == row.id).values(attempts=t.c.attempts + 1)
                    )
                    break
                published.append(row.id)
            if published:
                await session.execute(
                    update(t).where(t.c.id.in_(published)).values(published_at=self._clock.now())
                )
        OUTBOX_PUBLISHED.labels(self._service).inc(len(published))
        await self.update_gauges()
        return len(published)

    async def prune(self, older_than: timedelta = PRUNE_AFTER, batch: int = 5000) -> int:
        """Delete rows published more than `older_than` ago, in small batches.

        Published rows have no further use (consumers read the stream); keeping them makes the
        table and its vacuum work grow without bound.
        """
        t = self._t
        cutoff = self._clock.now() - older_than
        total = 0
        while True:
            async with self._sm() as session, session.begin():
                ids = select(t.c.id).where(t.c.published_at < cutoff).limit(batch)
                res = await session.execute(delete(t).where(t.c.id.in_(ids.scalar_subquery())))
                n = int(getattr(res, "rowcount", 0) or 0)
            total += n
            if n < batch:
                return total

    async def update_gauges(self) -> None:
        t = self._t
        async with self._sm() as session:
            count, oldest = (
                await session.execute(
                    select(func.count(), func.min(t.c.created_at)).where(t.c.published_at.is_(None))
                )
            ).one()
        OUTBOX_PENDING.labels(self._service).set(int(count))
        lag = 0.0
        if isinstance(oldest, datetime):
            lag = max(0.0, (self._clock.now() - oldest).total_seconds())
        OUTBOX_LAG.labels(self._service).set(lag)


async def run_relay_forever(
    relay: OutboxRelay, idle_sleep: float = 0.2, prune_every_s: float = 600.0
) -> None:
    """Loop publishing batches; sleeps briefly only when idle; prunes published rows."""
    import asyncio

    next_prune = time.monotonic()
    while True:
        started = time.monotonic()
        if started >= next_prune:
            next_prune = started + prune_every_s
            try:
                pruned = await relay.prune()
                if pruned:
                    log.info("outbox_pruned", rows=pruned)
            except Exception:
                log.exception("outbox_prune_error")
        try:
            n = await relay.run_once()
        except Exception:
            log.exception("outbox_relay_error")
            n = 0
        if n == 0:
            await asyncio.sleep(max(0.0, idle_sleep - (time.monotonic() - started)))


__all__ = [
    "OutboxRelay",
    "OutboxWriter",
    "outbox_table",
    "processed_events_table",
    "run_relay_forever",
]
