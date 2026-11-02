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


class AlertRaiser(StreamConsumer):
    """HELD/BLOCKED transfers and high async risk scores become fraud alerts (SPEC UC-10)."""

    def __init__(self, c: Container, stream: str, consumer: str = "alerts-1") -> None:
        super().__init__(c.redis, stream, "fraud-alerts", consumer)
        self.c = c

    async def handle(self, envelope: EventEnvelope) -> None:
        p = envelope.payload
        if envelope.event_type == "TransferStatusChanged" and p["to_status"] in ("HELD", "BLOCKED"):
            async with self.c.uow() as tx:
                t = await self.c.transfers.repo(tx).get(UUID(p["transfer_id"]))
            if t is None:
                return
            await self.c.fraud_ops.raise_alert(
                envelope.event_id,
                t["customer_id"],
                subject_type="TRANSFER",
                band="BLOCK" if p["to_status"] == "BLOCKED" else t["risk_band"],
                score=int(t["risk_score"] or 0),
                reasons=list(t.get("risk_reasons") or []),
                transfer_id=t["id"],
                assessment_id=t["risk_assessment_id"],
                amount_minor=int(t["amount_minor"]),
            )
        elif (
            envelope.event_type == "RiskAssessed"
            and p["subject_type"] in ("PAYEE_ADD", "LOGIN")
            and int(p["score"]) >= 600
        ):
            try:
                customer_id = UUID(p["customer_id"])
            except ValueError:
                return  # staff logins etc. are not customers
            await self.c.fraud_ops.raise_alert(
                envelope.event_id,
                customer_id,
                subject_type=p["subject_type"],
                band=p["band"],
                score=int(p["score"]),
                reasons=list(p.get("reasons") or []),
                transfer_id=None,
                assessment_id=UUID(p["assessment_id"]),
                amount_minor=0,
            )
