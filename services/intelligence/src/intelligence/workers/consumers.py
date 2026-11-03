"""Stream consumers: transaction facts, transfer funnel facts and fraud-case flags."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from pbip_common.events import EventEnvelope, Streams
from pbip_common.streams import StreamConsumer

from intelligence.bootstrap import Container


class Handler(StreamConsumer):
    def __init__(
        self,
        c: Container,
        stream: str,
        group: str,
        consumer: str,
        fn: Callable[[Container, EventEnvelope], Awaitable[None]],
    ) -> None:
        super().__init__(c.redis, stream, group, consumer)
        self.c = c
        self.fn = fn

    async def handle(self, envelope: EventEnvelope) -> None:
        await self.fn(self.c, envelope)


async def on_ledger(c: Container, e: EventEnvelope) -> None:
    # Idempotent through processed_events inside the same transaction as the insert.
    if e.event_type == "TransactionPosted":
        await c.intel.on_transaction(e.event_id, e.payload)


async def on_transfer(c: Container, e: EventEnvelope) -> None:
    # Upsert with greatest()/coalesce() is idempotent and order-tolerant.
    if e.event_type in ("TransferInitiated", "TransferStatusChanged"):
        await c.intel.on_transfer(e.payload, e.event_type)


async def on_case(c: Container, e: EventEnvelope) -> None:
    if e.event_type in ("CaseOpened", "CaseClosed"):
        await c.intel.on_case(e.payload, e.event_type)


def consumers(c: Container, host: str) -> list[Handler]:
    return [
        Handler(c, Streams.LEDGER, "intel-facts", host, on_ledger),
        Handler(c, Streams.TRANSFERS, "intel-funnel", host, on_transfer),
        Handler(c, Streams.CASES, "intel-flags", host, on_case),
    ]
