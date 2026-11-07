"""SQL access for rule/ruleset governance, approvals, model deployments, backtests and drift."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import String, any_, bindparam, func, select, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from risk_engine.infrastructure import tables as t


def _d(row: Any) -> dict[str, Any]:
    return dict(row._mapping) if row is not None else {}


class GovTx:
    """One transaction's worth of governance operations."""

    def __init__(self, s: AsyncSession) -> None:
        self.s = s

    # rules ---------------------------------------------------------------
    async def insert_rule(self, row: dict[str, Any]) -> None:
        await self.s.execute(t.rules.insert().values(**row))

    async def rule(self, rule_id: UUID, *, lock: bool = False) -> dict[str, Any] | None:
        q = select(t.rules).where(t.rules.c.id == rule_id)
        r = (await self.s.execute(q.with_for_update() if lock else q)).first()
        return _d(r) if r else None

    async def update_rule(self, rule_id: UUID, **values: Any) -> None:
        await self.s.execute(update(t.rules).where(t.rules.c.id == rule_id).values(**values))

    async def next_rule_version(self, rule_key: str) -> int:
        v = await self.s.scalar(
            select(func.max(t.rules.c.version)).where(t.rules.c.rule_key == rule_key)
        )
        return int(v or 0) + 1

    async def rules(self) -> list[dict[str, Any]]:
        rows = (
            await self.s.execute(select(t.rules).order_by(t.rules.c.rule_key, t.rules.c.version))
        ).all()
        return [_d(r) for r in rows]

    async def rules_by_ids(self, ids: list[UUID]) -> list[dict[str, Any]]:
        rows = (await self.s.execute(select(t.rules).where(t.rules.c.id.in_(ids)))).all()
        return [_d(r) for r in rows]

    # rulesets ------------------------------------------------------------
    async def active_ruleset(self, *, lock: bool = False) -> dict[str, Any]:
        q = select(t.rulesets).where(t.rulesets.c.active)
        return _d((await self.s.execute(q.with_for_update() if lock else q)).first())

    async def ruleset(self, version: int) -> dict[str, Any] | None:
        r = (
            await self.s.execute(select(t.rulesets).where(t.rulesets.c.version == version))
        ).first()
        return _d(r) if r else None

    async def rulesets(self) -> list[dict[str, Any]]:
        rows = (
            await self.s.execute(select(t.rulesets).order_by(t.rulesets.c.version.desc()))
        ).all()
        return [_d(r) for r in rows]

    async def activate_ruleset(
        self,
        version: int,
        rule_ids: list[UUID],
        by: str,
        previous: int | None,
        now: datetime,
        *,
        new: bool,
    ) -> None:
        await self.s.execute(update(t.rulesets).where(t.rulesets.c.active).values(active=False))
        if new:
            await self.s.execute(
                t.rulesets.insert().values(
                    version=version,
                    rule_ids=rule_ids,
                    activated_at=now,
                    activated_by=by,
                    previous_version=previous,
                    active=True,
                )
            )
        else:
            await self.s.execute(
                update(t.rulesets)
                .where(t.rulesets.c.version == version)
                .values(active=True, activated_at=now, activated_by=by)
            )

    async def max_ruleset_version(self) -> int:
        return int(await self.s.scalar(select(func.max(t.rulesets.c.version))) or 0)

    # backtests -----------------------------------------------------------
    async def snapshots(self, since: datetime, until: datetime) -> list[dict[str, Any]]:
        a = t.assessments
        rows = (
            await self.s.execute(
                select(a.c.subject_id, a.c.features, a.c.ml_score).where(
                    a.c.subject_type == "TRANSFER", a.c.created_at >= since, a.c.created_at < until
                )
            )
        ).all()
        return [_d(r) for r in rows]

    async def labels(self, ids: list[str]) -> dict[str, str]:
        if not ids:
            return {}
        rows = (
            await self.s.execute(
                # One array parameter: an IN list of every snapshot id exceeds Postgres's
                # 32,767-parameter limit once 30 days hold more assessments than that.
                select(t.fraud_labels.c.entity_id, t.fraud_labels.c.label).where(
                    t.fraud_labels.c.entity_id == any_(bindparam("ids", ids, type_=ARRAY(String)))
                )
            )
        ).all()
        return {r.entity_id: r.label for r in rows}

    async def insert_backtest(self, row: dict[str, Any]) -> None:
        await self.s.execute(t.backtests.insert().values(**row))

    async def backtest(self, backtest_id: UUID) -> dict[str, Any] | None:
        r = (
            await self.s.execute(select(t.backtests).where(t.backtests.c.id == backtest_id))
        ).first()
        return _d(r) if r else None

    # approvals -----------------------------------------------------------
    async def insert_approval(self, row: dict[str, Any]) -> None:
        await self.s.execute(t.approval_requests.insert().values(**row))

    async def approval(self, approval_id: UUID, *, lock: bool = False) -> dict[str, Any] | None:
        q = select(t.approval_requests).where(t.approval_requests.c.id == approval_id)
        r = (await self.s.execute(q.with_for_update() if lock else q)).first()
        return _d(r) if r else None

    async def pending_approval(self, kind: str, subject_id: str) -> dict[str, Any] | None:
        r = (
            await self.s.execute(
                select(t.approval_requests).where(
                    t.approval_requests.c.kind == kind,
                    t.approval_requests.c.subject_id == subject_id,
                    t.approval_requests.c.status == "PENDING",
                )
            )
        ).first()
        return _d(r) if r else None

    async def approvals(self, status: str | None) -> list[dict[str, Any]]:
        q = select(t.approval_requests).order_by(t.approval_requests.c.created_at.desc()).limit(200)
        if status:
            q = q.where(t.approval_requests.c.status == status)
        return [_d(r) for r in (await self.s.execute(q)).all()]

    async def decide(
        self, approval_id: UUID, status: str, checker: str, reason: str | None, now: datetime
    ) -> None:
        await self.s.execute(
            update(t.approval_requests)
            .where(t.approval_requests.c.id == approval_id)
            .values(status=status, checker_id=checker, decision_reason=reason, decided_at=now)
        )

    # models --------------------------------------------------------------
    async def deployments(self, *, active_only: bool = True) -> list[dict[str, Any]]:
        q = select(t.model_deployments).order_by(t.model_deployments.c.created_at.desc())
        if active_only:
            q = q.where(t.model_deployments.c.status == "ACTIVE")
        return [_d(r) for r in (await self.s.execute(q)).all()]

    async def retire_role(self, role: str) -> None:
        await self.s.execute(
            update(t.model_deployments)
            .where(t.model_deployments.c.role == role, t.model_deployments.c.status == "ACTIVE")
            .values(status="RETIRED")
        )

    async def insert_deployment(self, row: dict[str, Any]) -> None:
        await self.s.execute(t.model_deployments.insert().values(**row))

    async def shadow_rows(self, version: str, limit: int = 20000) -> list[dict[str, Any]]:
        a = t.assessments
        rows = (
            await self.s.execute(
                select(a.c.subject_id, a.c.score, a.c.ml_score, a.c.shadow_score, a.c.latency_ms)
                .where(a.c.shadow_model_version == version)
                .order_by(a.c.created_at.desc())
                .limit(limit)
            )
        ).all()
        return [_d(r) for r in rows]

    # drift ---------------------------------------------------------------
    async def recent_features(self, since: datetime) -> list[dict[str, Any]]:
        a = t.assessments
        rows = (
            await self.s.execute(
                select(a.c.features, a.c.ml_score, a.c.band).where(
                    a.c.subject_type == "TRANSFER", a.c.created_at >= since
                )
            )
        ).all()
        return [_d(r) for r in rows]

    async def insert_drift(self, row: dict[str, Any]) -> None:
        await self.s.execute(t.drift_reports.insert().values(**row))

    async def latest_drift(self) -> dict[str, Any] | None:
        r = (
            await self.s.execute(
                select(t.drift_reports).order_by(t.drift_reports.c.run_at.desc()).limit(1)
            )
        ).first()
        return _d(r) if r else None


class SqlGovernanceStore:
    def __init__(self, sm: async_sessionmaker[AsyncSession]) -> None:
        self._sm = sm

    @asynccontextmanager
    async def unit(self) -> AsyncIterator[GovTx]:
        async with self._sm() as s, s.begin():
            yield GovTx(s)
