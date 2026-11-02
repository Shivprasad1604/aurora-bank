from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol


class AuditRepository(Protocol):
    async def lock_chain(self) -> None:
        """Serialise appends (transaction-scoped advisory lock)."""
        ...

    async def last(self) -> tuple[int, str] | None: ...

    async def insert(self, row: dict[str, Any]) -> None: ...

    def iterate(self, batch: int = 5000) -> AsyncIterator[dict[str, Any]]: ...

    async def search(
        self,
        entity_type: str | None,
        entity_id: str | None,
        actor_id: str | None,
        limit: int,
        before_seq: int | None,
    ) -> list[dict[str, Any]]: ...
