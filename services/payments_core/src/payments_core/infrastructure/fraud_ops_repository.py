"""SQL repository for fraud operations."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.crypto import EnvelopeCipher
from pbip_common.ids import uuid7
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from payments_core.infrastructure import tables as t
from payments_core.infrastructure.db import SqlTx


def _d(r: Any) -> dict[str, Any]:
    return dict(r._mapping)


class SqlFraudOpsRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session
        self._cipher: EnvelopeCipher = tx.context["cipher"]

    # staff ---------------------------------------------------------------
    async def ensure_staff(
        self, sub: str, name: str, roles: list[str], now: datetime
    ) -> dict[str, Any]:
        await self._s.execute(
            pg_insert(t.staff_ref)
            .values(
                staff_id=sub,
                keycloak_sub=sub,
                display_name=name or sub,
                roles=roles,
                queues=["fraud", "supervisor"] if "FRAUD_SUPERVISOR" in roles else ["fraud"],
                created_at=now,
            )
            .on_conflict_do_update(index_elements=[t.staff_ref.c.staff_id], set_={"roles": roles})
        )
        r = (
            await self._s.execute(select(t.staff_ref).where(t.staff_ref.c.staff_id == sub))
        ).first()
        return _d(r)

    # cases ---------------------------------------------------------------
    async def open_case_for(self, customer_id: UUID, since: datetime) -> dict[str, Any] | None:
        r = (
            await self._s.execute(
                select(t.cases)
                .where(
                    t.cases.c.customer_id == customer_id,
                    t.cases.c.status != "CLOSED",
                    t.cases.c.created_at >= since,
                )
                .order_by(t.cases.c.created_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).first()
        return _d(r) if r else None

    async def insert_case(self, row: dict[str, Any]) -> None:
        await self._s.execute(t.cases.insert().values(**row))

    async def case(self, case_id: UUID, *, lock: bool = False) -> dict[str, Any] | None:
        q = select(t.cases).where(t.cases.c.id == case_id)
        r = (await self._s.execute(q.with_for_update() if lock else q)).first()
        return _d(r) if r else None

    async def update_case(self, case_id: UUID, **values: Any) -> None:
        await self._s.execute(
            update(t.cases)
            .where(t.cases.c.id == case_id)
            .values(**values, version=t.cases.c.version + 1)
        )

    async def add_event(
        self, case_id: UUID, type_: str, actor: str, payload: dict[str, Any], now: datetime
    ) -> None:
        await self._s.execute(
            t.case_events.insert().values(
                id=uuid7(),
                case_id=case_id,
                type=type_,
                actor_id=actor,
                payload=payload,
                occurred_at=now,
            )
        )

    async def events(self, case_id: UUID) -> list[dict[str, Any]]:
        rows = (
            await self._s.execute(
                select(t.case_events)
                .where(t.case_events.c.case_id == case_id)
                .order_by(t.case_events.c.occurred_at, t.case_events.c.id)
            )
        ).all()
        return [_d(r) for r in rows]

    # alerts --------------------------------------------------------------
    async def insert_alert(self, row: dict[str, Any]) -> bool:
        res = await self._s.execute(
            pg_insert(t.alerts)
            .values(**row)
            .on_conflict_do_nothing(index_elements=[t.alerts.c.source_event_id])
            .returning(t.alerts.c.id)
        )
        return res.first() is not None

    async def alert(self, alert_id: UUID, *, lock: bool = False) -> dict[str, Any] | None:
        q = select(t.alerts).where(t.alerts.c.id == alert_id)
        r = (await self._s.execute(q.with_for_update() if lock else q)).first()
        return _d(r) if r else None

    async def update_alert(self, alert_id: UUID, **values: Any) -> None:
        await self._s.execute(
            update(t.alerts)
            .where(t.alerts.c.id == alert_id)
            .values(**values, version=t.alerts.c.version + 1)
        )

    async def alerts_for_customer(self, customer_id: UUID, limit: int = 50) -> list[dict[str, Any]]:
        rows = (
            await self._s.execute(
                select(t.alerts)
                .where(t.alerts.c.customer_id == customer_id)
                .order_by(t.alerts.c.created_at.desc())
                .limit(limit)
            )
        ).all()
        return [_d(r) for r in rows]

    async def alerts_for_case(self, case_id: UUID) -> list[dict[str, Any]]:
        rows = (
            await self._s.execute(
                select(t.alerts)
                .where(t.alerts.c.case_id == case_id)
                .order_by(t.alerts.c.created_at)
            )
        ).all()
        return [_d(r) for r in rows]

    async def queue(
        self,
        queues: list[str] | None,
        me: str,
        statuses: list[str],
        priority: str | None,
        limit: int,
    ) -> list[dict[str, Any]]:
        q = select(t.alerts).where(t.alerts.c.status.in_(statuses))
        if queues is not None:  # analysts: their queues, unassigned or assigned to them
            q = q.where(
                t.alerts.c.queue.in_(queues),
                or_(t.alerts.c.assigned_to.is_(None), t.alerts.c.assigned_to == me),
            )
        if priority:
            q = q.where(t.alerts.c.priority == priority)
        order = func.array_position(["CRITICAL", "HIGH", "MEDIUM"], t.alerts.c.priority)
        rows = (await self._s.execute(q.order_by(order, t.alerts.c.created_at).limit(limit))).all()
        return [_d(r) for r in rows]

    async def sla_breaches(self, now: datetime) -> list[dict[str, Any]]:
        rows = (
            await self._s.execute(
                select(t.alerts)
                .where(
                    t.alerts.c.status.in_(("NEW", "ASSIGNED", "IN_REVIEW")),
                    or_(
                        and_(
                            t.alerts.c.escalated_at.is_(None),
                            t.alerts.c.picked_up_at.is_(None),
                            t.alerts.c.sla_pickup_due < now,
                        ),
                        and_(
                            t.alerts.c.resolve_breached_at.is_(None),
                            t.alerts.c.sla_resolve_due < now,
                        ),
                    ),
                )
                .with_for_update(skip_locked=True)
                .limit(500)
            )
        ).all()
        return [_d(r) for r in rows]

    # actions / approvals ------------------------------------------------
    async def insert_action(self, row: dict[str, Any]) -> None:
        await self._s.execute(t.case_actions.insert().values(**row))

    async def action(self, action_id: UUID) -> dict[str, Any] | None:
        r = (
            await self._s.execute(select(t.case_actions).where(t.case_actions.c.id == action_id))
        ).first()
        return _d(r) if r else None

    async def action_by_key(self, case_id: UUID, key: str) -> dict[str, Any] | None:
        r = (
            await self._s.execute(
                select(t.case_actions).where(
                    t.case_actions.c.case_id == case_id, t.case_actions.c.idempotency_key == key
                )
            )
        ).first()
        return _d(r) if r else None

    async def update_action(self, action_id: UUID, **values: Any) -> None:
        await self._s.execute(
            update(t.case_actions).where(t.case_actions.c.id == action_id).values(**values)
        )

    async def actions(self, case_id: UUID) -> list[dict[str, Any]]:
        rows = (
            await self._s.execute(
                select(t.case_actions)
                .where(t.case_actions.c.case_id == case_id)
                .order_by(t.case_actions.c.created_at)
            )
        ).all()
        return [_d(r) for r in rows]

    async def insert_approval(self, row: dict[str, Any]) -> None:
        await self._s.execute(t.fo_approvals.insert().values(**row))

    async def approval(self, approval_id: UUID, *, lock: bool = False) -> dict[str, Any] | None:
        q = select(t.fo_approvals).where(t.fo_approvals.c.id == approval_id)
        r = (await self._s.execute(q.with_for_update() if lock else q)).first()
        return _d(r) if r else None

    async def approvals(self, status: str | None) -> list[dict[str, Any]]:
        q = select(t.fo_approvals).order_by(t.fo_approvals.c.created_at.desc()).limit(200)
        if status:
            q = q.where(t.fo_approvals.c.status == status)
        return [_d(r) for r in (await self._s.execute(q)).all()]

    async def decide_approval(
        self, approval_id: UUID, status: str, checker: str, now: datetime
    ) -> None:
        await self._s.execute(
            update(t.fo_approvals)
            .where(t.fo_approvals.c.id == approval_id)
            .values(status=status, checker_id=checker, decided_at=now)
        )

    # labels / reputation -------------------------------------------------
    async def upsert_label(
        self,
        entity_type: str,
        entity_id: str,
        label: str,
        source: str,
        case_id: UUID | None,
        now: datetime,
    ) -> None:
        await self._s.execute(
            pg_insert(t.fraud_labels)
            .values(
                id=uuid7(),
                entity_type=entity_type,
                entity_id=entity_id,
                label=label,
                source=source,
                case_id=case_id,
                labelled_at=now,
            )
            .on_conflict_do_update(
                index_elements=["entity_type", "entity_id", "source"],
                set_={"label": label, "case_id": case_id, "labelled_at": now},
            )
        )

    async def labels(self) -> list[dict[str, Any]]:
        return [_d(r) for r in (await self._s.execute(select(t.fraud_labels))).all()]

    async def report_payee(
        self, account_hmac: str, bank_code: str, now: datetime, block: bool
    ) -> int:
        stmt = pg_insert(t.payee_reputation).values(
            account_number_hmac=account_hmac,
            bank_code=bank_code,
            confirmed_reports=1,
            last_reported_at=now,
            blocked=block,
        )
        res = await self._s.execute(
            stmt.on_conflict_do_update(
                index_elements=["account_number_hmac", "bank_code"],
                set_={
                    "confirmed_reports": t.payee_reputation.c.confirmed_reports + 1,
                    "last_reported_at": now,
                    "blocked": t.payee_reputation.c.blocked | stmt.excluded.blocked,
                },
            ).returning(t.payee_reputation.c.confirmed_reports)
        )
        return int(res.scalar_one())

    async def reputation(self, account_hmac: str, bank_code: str) -> dict[str, Any] | None:
        r = (
            await self._s.execute(
                select(t.payee_reputation).where(
                    t.payee_reputation.c.account_number_hmac == account_hmac,
                    t.payee_reputation.c.bank_code == bank_code,
                )
            )
        ).first()
        return _d(r) if r else None

    # customer ------------------------------------------------------------
    async def set_frozen(
        self, customer_id: UUID, frozen: bool, reason: str | None, now: datetime
    ) -> None:
        await self._s.execute(
            update(t.customers_ref)
            .where(t.customers_ref.c.customer_id == customer_id)
            .values(
                outgoing_frozen=frozen,
                frozen_reason=reason if frozen else None,
                frozen_at=now if frozen else None,
                updated_at=now,
                version=t.customers_ref.c.version + 1,
            )
        )

    async def customer_summary(self, customer_id: UUID) -> dict[str, Any] | None:
        r = (
            await self._s.execute(
                select(
                    t.customers_ref,
                    t.customer_profile.c.city,
                    t.customer_profile.c.age_band,
                    t.customer_profile.c.email_enc,
                    t.customer_profile.c.phone_enc,
                )
                .join(
                    t.customer_profile,
                    t.customer_profile.c.customer_id == t.customers_ref.c.customer_id,
                    isouter=True,
                )
                .where(t.customers_ref.c.customer_id == customer_id)
            )
        ).first()
        return _d(r) if r else None

    def decrypt(self, value: str | None) -> str | None:
        return self._cipher.decrypt(value) if value else None

    async def payee_of_transfer(self, transfer_id: UUID) -> dict[str, Any] | None:
        r = (
            await self._s.execute(
                select(t.payees)
                .join(t.transfers, t.transfers.c.payee_id == t.payees.c.id)
                .where(t.transfers.c.id == transfer_id)
            )
        ).first()
        return _d(r) if r else None

    # dashboard -----------------------------------------------------------
    async def overview(self, now: datetime) -> dict[str, Any]:
        a = t.alerts
        open_rows = (
            await self._s.execute(
                select(a.c.priority, func.count())
                .where(a.c.status.in_(("NEW", "ASSIGNED", "IN_REVIEW")))
                .group_by(a.c.priority)
            )
        ).all()
        breaches = await self._s.scalar(
            select(func.count()).where(
                a.c.status.in_(("NEW", "ASSIGNED", "IN_REVIEW")), a.c.escalated_at.is_not(None)
            )
        )
        held = await self._s.scalar(
            select(func.coalesce(func.sum(t.transfers.c.amount_minor), 0)).where(
                t.transfers.c.status == "HELD"
            )
        )
        prevented = await self._s.scalar(
            select(func.coalesce(func.sum(t.transfers.c.amount_minor), 0)).where(
                t.transfers.c.status.in_(("BLOCKED", "CANCELLED")),
                t.transfers.c.failure_code.in_(("RISK_BLOCKED", "REJECTED_BY_FRAUD_OPS")),
            )
        )
        closed = (
            await self._s.execute(
                select(
                    t.cases.c.outcome,
                    func.count(),
                    func.avg(func.extract("epoch", t.cases.c.closed_at - t.cases.c.created_at)),
                )
                .where(t.cases.c.status == "CLOSED")
                .group_by(t.cases.c.outcome)
            )
        ).all()
        total_closed = sum(int(r[1]) for r in closed)
        genuine = sum(int(r[1]) for r in closed if r[0] == "GENUINE")
        mttr = (
            sum(float(r[2] or 0) * int(r[1]) for r in closed) / total_closed
            if total_closed
            else None
        )
        failsafe = await self._s.scalar(
            select(func.count())
            .select_from(t.transfers)
            .where(t.transfers.c.risk_decision_source == "FAILSAFE")
        )
        return {
            "open_alerts_by_priority": {p: int(c) for p, c in open_rows},
            "sla_breaches_open": int(breaches or 0),
            "value_held_minor": int(held or 0),
            "value_prevented_minor": int(prevented or 0),
            "false_positive_rate": genuine / total_closed if total_closed else None,
            "mean_time_to_resolve_seconds": mttr,
            "failsafe_decisions": int(failsafe or 0),
            "cases_closed": total_closed,
        }


SqlTx.register("fraud_ops", SqlFraudOpsRepository)
