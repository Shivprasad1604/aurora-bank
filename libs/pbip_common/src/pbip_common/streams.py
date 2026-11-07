"""Redis Streams consumer base (SPEC 7.5).

Semantics: at-least-once delivery from Redis, made effectively-once by handlers that record
`(event_id, consumer)` in `processed_events` inside their own DB transaction. A message is
XACKed only after the handler succeeds. Failures leave it pending; it is retried by
XAUTOCLAIM after a back-off, and moved to `<stream>.dlq` after `max_attempts` failures.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from typing import Any

import structlog
from prometheus_client import Counter, Gauge
from sqlalchemy import Table
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from pbip_common.clock import Clock
from pbip_common.events import EventEnvelope

log = structlog.get_logger(__name__)

DLQ_MESSAGES = Counter("dlq_messages_total", "Messages moved to a DLQ", ["stream", "group"])
CONSUMED = Counter("stream_messages_consumed_total", "Messages handled", ["stream", "group"])
PENDING = Gauge(
    "stream_pending_messages",
    "Pending messages per group",
    ["stream", "group"],
    multiprocess_mode="livemax",
)


async def mark_processed(
    session: AsyncSession, table: Table, event_id: Any, consumer: str, clock: Clock
) -> bool:
    """Record that `consumer` processed `event_id`. Returns False if it already had.

    Call inside the handler's transaction so the side effects and the marker commit together.
    """
    result = await session.execute(
        insert(table)
        .values(event_id=event_id, consumer=consumer, processed_at=clock.now())
        .on_conflict_do_nothing()
        .returning(table.c.event_id)
    )
    return result.first() is not None


class StreamConsumer(ABC):
    """Subclass and implement `handle`. Run with `run_forever()`."""

    max_attempts = 5
    reclaim_idle_ms = 5_000
    block_ms = 1_000
    batch = 100

    def __init__(self, redis: Any, stream: str, group: str, consumer: str) -> None:
        self.redis = redis
        self.stream = stream
        self.group = group
        self.consumer = consumer
        self._failures_key = f"{stream}:{group}:failures"

    @property
    def dlq(self) -> str:
        return f"{self.stream}.dlq"

    @abstractmethod
    async def handle(self, envelope: EventEnvelope) -> None:
        """Process one event. Must be idempotent; raise to signal failure."""

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception as exc:  # BUSYGROUP: group already exists
            if "BUSYGROUP" not in str(exc):
                raise

    async def _process(self, msg_id: Any, fields: dict[Any, Any]) -> None:
        try:
            envelope = EventEnvelope.from_stream_fields(fields)
            await self.handle(envelope)
        except Exception as exc:
            attempts = int(await self.redis.hincrby(self._failures_key, msg_id, 1))
            log.warning(
                "stream_handler_failed",
                stream=self.stream,
                group=self.group,
                msg_id=str(msg_id),
                attempts=attempts,
                error=type(exc).__name__,
            )
            if attempts >= self.max_attempts:
                await self.redis.xadd(
                    self.dlq,
                    {
                        **{_s(k): _s(v) for k, v in fields.items()},
                        "error": type(exc).__name__,
                        "source_id": _s(msg_id),
                        "group": self.group,
                    },
                )
                await self.redis.xack(self.stream, self.group, msg_id)
                await self.redis.hdel(self._failures_key, msg_id)
                DLQ_MESSAGES.labels(self.stream, self.group).inc()
            return
        await self.redis.xack(self.stream, self.group, msg_id)
        await self.redis.hdel(self._failures_key, msg_id)
        CONSUMED.labels(self.stream, self.group).inc()

    async def poll_once(self, block_ms: int | None = None) -> int:
        """Read new messages for this consumer and process them. Returns count."""
        resp = await self.redis.xreadgroup(
            self.group,
            self.consumer,
            {self.stream: ">"},
            count=self.batch,
            block=self.block_ms if block_ms is None else block_ms,
        )
        n = 0
        for _stream, messages in resp or []:
            for msg_id, fields in messages:
                await self._process(msg_id, fields)
                n += 1
        return n

    async def reclaim_once(self, min_idle_ms: int | None = None) -> int:
        """Claim messages idle longer than `min_idle_ms` (failed or from a crashed consumer)."""
        idle = self.reclaim_idle_ms if min_idle_ms is None else min_idle_ms
        result = await self.redis.xautoclaim(
            self.stream,
            self.group,
            self.consumer,
            min_idle_time=idle,
            start_id="0-0",
            count=self.batch,
        )
        messages = result[1] if len(result) > 1 else []
        n = 0
        for msg_id, fields in messages:
            if fields is None:  # entry trimmed from the stream
                await self.redis.xack(self.stream, self.group, msg_id)
                continue
            await self._process(msg_id, fields)
            n += 1
        return n

    async def run_forever(self) -> None:
        await self.ensure_group()
        log.info("consumer_started", stream=self.stream, group=self.group, consumer=self.consumer)
        tick = 0
        while True:
            try:
                await self.poll_once()
                tick += 1
                if tick % 5 == 0:
                    await self.reclaim_once()
                    info = await self.redis.xpending(self.stream, self.group)
                    PENDING.labels(self.stream, self.group).set(_pending_count(info))
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("consumer_loop_error", stream=self.stream)
                await asyncio.sleep(1.0)


def _s(v: Any) -> str:
    return v.decode() if isinstance(v, bytes) else str(v)


def _pending_count(info: Any) -> int:
    if isinstance(info, dict):
        return int(info.get("pending", 0))
    if isinstance(info, list | tuple) and info:
        return int(info[0])
    return 0
