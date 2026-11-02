from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from payments_core.domain.otp import Challenge
from payments_core.domain.transfers.model import Limits, Usage


class TransfersRepository(Protocol):
    async def insert(self, row: dict[str, Any]) -> None: ...

    async def get(
        self, transfer_id: UUID, *, customer_id: UUID | None = None, for_update: bool = False
    ) -> dict[str, Any] | None: ...

    async def update(self, transfer_id: UUID, values: dict[str, Any]) -> None: ...

    async def add_event(
        self,
        transfer_id: UUID,
        from_status: str | None,
        to_status: str,
        reason: str | None,
        actor: str,
        at: datetime,
    ) -> None: ...

    async def events(self, transfer_id: UUID) -> list[dict[str, Any]]: ...

    async def list_for_customer(
        self, customer_id: UUID, limit: int, after: tuple[datetime, UUID] | None
    ) -> list[dict[str, Any]]: ...

    async def usage(
        self, customer_id: UUID, day_start: datetime, payee_id: UUID | None, since_24h: datetime
    ) -> Usage: ...

    async def stale_in_flight(self, older_than: datetime, limit: int) -> list[UUID]: ...


class LimitsRepository(Protocol):
    async def for_tier(self, tier: str) -> Limits: ...


class ChallengesRepository(Protocol):
    async def insert(self, ch: Challenge) -> None: ...

    async def get(self, challenge_id: UUID, *, for_update: bool = False) -> Challenge | None: ...

    async def save(self, ch: Challenge) -> None: ...

    async def latest_for_subject(
        self, subject_id: UUID, *, for_update: bool = False
    ) -> Challenge | None: ...


class NotificationsRepository(Protocol):
    async def insert(
        self,
        customer_id: UUID,
        type_: str,
        title: str,
        body: str,
        related: str | None,
        now: datetime,
    ) -> UUID: ...

    async def list_recent(self, customer_id: UUID, limit: int) -> list[dict[str, Any]]: ...

    async def mark_read(self, customer_id: UUID, notification_id: UUID, now: datetime) -> bool: ...

    async def contact_email(self, customer_id: UUID) -> str | None: ...


class IdempotencyRepository(Protocol):
    async def get(self, customer_id: UUID, key: str) -> dict[str, Any] | None: ...

    async def save(
        self,
        customer_id: UUID,
        key: str,
        request_hash: str,
        status: int,
        body: Any,
        expires_at: datetime,
        now: datetime,
    ) -> None: ...
