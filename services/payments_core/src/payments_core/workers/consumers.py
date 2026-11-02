"""Stream consumers owned by payments_core."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pbip_common.events import EventEnvelope, Streams
from pbip_common.streams import StreamConsumer, mark_processed

from payments_core.bootstrap import Container
from payments_core.infrastructure import tables as t


class AuditWriter(StreamConsumer):
    """The single writer of the audit hash chain (SPEC 7.5)."""

    def __init__(self, c: Container, consumer: str = "audit-writer-1") -> None:
        super().__init__(c.redis, Streams.AUDIT, "audit-writer", consumer)
        self.c = c

    async def handle(self, envelope: EventEnvelope) -> None:
        async with self.c.uow() as tx:
            if not await mark_processed(
                tx.session, t.processed_events, envelope.event_id, self.group, self.c.clock
            ):
                return
            payload: dict[str, Any] = dict(envelope.payload)
            await self.c.audit.append(tx, payload)


class ExternalPaymentSender(StreamConsumer):
    """Executes `SendExternalPayment` commands: submit to the network → SENT_TO_NETWORK."""

    def __init__(self, c: Container, consumer: str = "network-sender-1") -> None:
        super().__init__(c.redis, Streams.COMMANDS, "network-sender", consumer)
        self.c = c

    async def handle(self, envelope: EventEnvelope) -> None:
        if envelope.event_type != "SendExternalPayment":
            return
        async with self.c.uow() as tx:
            if not await mark_processed(
                tx.session, t.processed_events, envelope.event_id, self.group, self.c.clock
            ):
                return
        await self.c.transfers.send_external(UUID(envelope.payload["transfer_id"]))
