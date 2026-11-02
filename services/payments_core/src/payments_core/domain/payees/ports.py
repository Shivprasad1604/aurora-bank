from __future__ import annotations

from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from payments_core.domain.payees.model import PayeeView


class PayeesRepository(Protocol):
    async def count_usable(self, customer_id: UUID) -> int: ...

    async def find_existing(
        self, customer_id: UUID, account_hmac: str, bank_code: str
    ) -> PayeeView | None: ...

    async def insert(self, row: dict[str, Any]) -> None: ...

    async def get(
        self, customer_id: UUID, payee_id: UUID, *, for_update: bool = False
    ) -> PayeeView | None: ...

    async def list_usable(self, customer_id: UUID) -> list[PayeeView]: ...

    async def set_status(
        self, payee_id: UUID, status: str, now: datetime, *, cooling_until: datetime | None = None
    ) -> None: ...

    async def due_for_activation(self, now: datetime, limit: int) -> list[PayeeView]: ...

    async def lookup_internal(self, account_hmac: str) -> tuple[UUID, UUID, str] | None:
        """(account_id, customer_id, holder display name) for an Aurora account."""
        ...

    async def account_number(self, payee_id: UUID) -> str: ...
