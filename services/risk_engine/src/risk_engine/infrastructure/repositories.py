"""SQL implementations of the risk_engine ports."""

from __future__ import annotations

import asyncio
import time
from typing import Any
from uuid import UUID

from pbip_common.clock import Clock
from pbip_common.errors import NotFound
from pbip_common.events import Streams
from pbip_common.outbox import OutboxWriter
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from risk_engine.domain.rules import Rule
from risk_engine.infrastructure import tables as t


class SqlRulesSource:
    """Active ruleset, cached briefly; invalidated on activation/rollback."""

    def __init__(self, sm: async_sessionmaker[AsyncSession], ttl: float) -> None:
        self._sm, self._ttl = sm, ttl
        self._loaded = 0.0
        self._value: tuple[int, list[Rule]] = (0, [])
        self._lock = asyncio.Lock()

    def invalidate(self) -> None:
        self._loaded = 0.0

    async def active(self) -> tuple[int, list[Rule]]:
        fresh = time.monotonic() - self._loaded < self._ttl
        if fresh:
            return self._value
        if self._value[1] and self._lock.locked():
            return self._value  # someone is refreshing: serve the cached ruleset meanwhile
        async with self._lock:  # single flight: one DB query per expiry, not one per request
            if time.monotonic() - self._loaded < self._ttl:
                return self._value
            self._value = await self._load()
            self._loaded = time.monotonic()
        return self._value

    async def _load(self) -> tuple[int, list[Rule]]:
        async with self._sm() as s:
            rs = (await s.execute(select(t.rulesets).where(t.rulesets.c.active))).first()
            if rs is None:
                raise NotFound("no active ruleset")
            rows = (await s.execute(select(t.rules).where(t.rules.c.id.in_(rs.rule_ids)))).all()
        rules = [
            Rule(
                str(r.id),
                r.rule_key,
                r.name,
                r.condition,
                r.score_weight,
                r.is_hard_floor,
                r.floor_band,
                r.version,
            )
            for r in rows
        ]
        return int(rs.version), sorted(rules, key=lambda r: r.rule_key)


class SqlAssessmentRepository:
    def __init__(self, sm: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._sm = sm
        self._outbox = OutboxWriter(t.outbox, "risk_engine", clock)

    async def save(self, row: dict[str, Any], event: dict[str, Any]) -> None:
        async with self._sm() as s, s.begin():
            # Scoring is on the payment's critical path (150 ms budget); don't wait for the WAL
            # flush. Bounded loss window (~wal_writer_delay) on a Postgres crash only — ADR 0006.
            await s.execute(text("SET LOCAL synchronous_commit TO OFF"))
            await s.execute(t.assessments.insert().values(**row))
            await self._outbox.add(
                s, Streams.ASSESSMENTS, "RiskAssessed", event, customer_id=row["customer_id"]
            )

    async def get(self, assessment_id: UUID) -> dict[str, Any] | None:
        async with self._sm() as s:
            r = (
                (await s.execute(select(t.assessments).where(t.assessments.c.id == assessment_id)))
                .mappings()
                .first()
            )
        return dict(r) if r else None
