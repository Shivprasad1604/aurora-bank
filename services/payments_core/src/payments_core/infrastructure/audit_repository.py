"""SQL implementation of the audit log port."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC
from typing import Any

from sqlalchemy import select, text

from payments_core.infrastructure import tables as t
from payments_core.infrastructure.db import SqlTx

AUDIT_CHAIN_LOCK = 0x41_55_44_49_54  # "AUDIT"


class SqlAuditRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session

    async def lock_chain(self) -> None:
        await self._s.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": AUDIT_CHAIN_LOCK})

    async def last(self) -> tuple[int, str] | None:
        r = (
            await self._s.execute(
                select(t.audit_events.c.seq, t.audit_events.c.hash)
                .order_by(t.audit_events.c.seq.desc())
                .limit(1)
            )
        ).first()
        return (int(r.seq), str(r.hash)) if r else None

    async def insert(self, row: dict[str, Any]) -> None:
        await self._s.execute(t.audit_events.insert().values(**row))

    async def iterate(self, batch: int = 5000) -> AsyncIterator[dict[str, Any]]:
        last = 0
        while True:
            rows = (
                (
                    await self._s.execute(
                        select(t.audit_events)
                        .where(t.audit_events.c.seq > last)
                        .order_by(t.audit_events.c.seq)
                        .limit(batch)
                    )
                )
                .mappings()
                .all()
            )
            if not rows:
                return
            for r in rows:
                d = dict(r)
                d["occurred_at"] = d["occurred_at"].astimezone(UTC)
                yield d
            last = int(rows[-1]["seq"])

    async def search(
        self,
        entity_type: str | None,
        entity_id: str | None,
        actor_id: str | None,
        limit: int,
        before_seq: int | None,
    ) -> list[dict[str, Any]]:
        a = t.audit_events
        q = select(a).order_by(a.c.seq.desc()).limit(limit)
        if entity_type:
            q = q.where(a.c.entity_type == entity_type)
        if entity_id:
            q = q.where(a.c.entity_id == entity_id)
        if actor_id:
            q = q.where(a.c.actor_id == actor_id)
        if before_seq:
            q = q.where(a.c.seq < before_seq)
        return [dict(r) for r in (await self._s.execute(q)).mappings().all()]


SqlTx.register("audit_log", SqlAuditRepository)
