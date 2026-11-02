"""Outbox-backed event and audit sinks."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import structlog
from pbip_common.events import Streams
from pbip_common.ids import uuid7

from payments_core.domain.shared.ports import Actor
from payments_core.infrastructure.db import SqlTx


class OutboxEventSink:
    def __init__(self, tx: SqlTx) -> None:
        self._tx = tx

    async def emit(
        self,
        stream: str,
        event_type: str,
        payload: dict[str, Any],
        *,
        customer_id: str | None = None,
        subject_id: str | None = None,
    ) -> UUID:
        trace_id = structlog.contextvars.get_contextvars().get("trace_id")
        return await self._tx.outbox.add(
            self._tx.session,
            stream,
            event_type,
            payload,
            customer_id=customer_id,
            subject_id=subject_id,
            trace_id=trace_id,
        )


class OutboxAuditSink:
    """Audit events go through the outbox to the single audit writer (keeps the chain linear)."""

    def __init__(self, tx: SqlTx) -> None:
        self._tx = tx

    async def record(
        self,
        action: str,
        entity_type: str,
        entity_id: str | None,
        actor: Actor,
        *,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> None:
        trace_id = structlog.contextvars.get_contextvars().get("trace_id")
        await self._tx.outbox.add(
            self._tx.session,
            Streams.AUDIT,
            "AuditEvent",
            {
                "id": str(uuid7()),
                "occurred_at": self._tx.clock.now().isoformat(),
                "actor_type": actor.actor_type,
                "actor_id": actor.actor_id,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "before": before,
                "after": after,
                "reason": reason,
                "ip": actor.ip,
                "user_agent": (actor.user_agent or "")[:300] or None,
                "device_id": actor.device_id,
                "trace_id": trace_id,
            },
            trace_id=trace_id,
        )


SqlTx.register("events", OutboxEventSink)
SqlTx.register("audit", OutboxAuditSink)
