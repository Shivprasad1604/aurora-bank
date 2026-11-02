"""Cross-cutting ports: event emission, audit, and the transaction (unit of work)."""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID


class EventSink(Protocol):
    """Writes events to the transactional outbox (same DB transaction as the change)."""

    async def emit(
        self,
        stream: str,
        event_type: str,
        payload: dict[str, Any],
        *,
        customer_id: str | None = None,
        subject_id: str | None = None,
    ) -> UUID: ...


class Actor(Protocol):
    actor_type: str  # CUSTOMER | STAFF | SYSTEM | SERVICE
    actor_id: str | None
    ip: str | None
    user_agent: str | None
    device_id: str | None


class AuditSink(Protocol):
    """Records an audit event; delivered through the outbox to the single audit writer."""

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
    ) -> None: ...
