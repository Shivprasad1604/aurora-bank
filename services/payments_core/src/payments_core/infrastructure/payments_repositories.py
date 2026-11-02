"""SQL repositories for payees, transfers, OTP challenges, limits, notifications, idempotency."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.crypto import EnvelopeCipher
from pbip_common.ids import uuid7
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from payments_core.domain.otp import Challenge
from payments_core.domain.payees.model import PayeeStatus, PayeeView
from payments_core.domain.transfers.model import Limits, Usage
from payments_core.infrastructure import tables as t
from payments_core.infrastructure.db import SqlTx

NOT_SPENT = ("CANCELLED", "BLOCKED", "REVERSED")


def _payee(r: Any) -> PayeeView:
    return PayeeView(
        str(r.id),
        str(r.customer_id),
        r.display_name,
        r.last4,
        r.bank_code,
        r.is_internal,
        str(r.internal_account_id) if r.internal_account_id else None,
        PayeeStatus(r.status),
        r.cooling_until,
        r.name_check_result,
        r.name_check_score,
        r.matched_name_masked,
        r.no_match_acknowledged,
        r.account_number_hmac,
        r.created_at,
    )


class SqlPayeesRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session
        self._cipher: EnvelopeCipher = tx.context["cipher"]

    async def count_usable(self, customer_id: UUID) -> int:
        return int(
            await self._s.scalar(
                select(func.count())
                .select_from(t.payees)
                .where(
                    t.payees.c.customer_id == customer_id,
                    t.payees.c.status.in_(("COOLING", "ACTIVE")),
                )
            )
            or 0
        )

    async def find_existing(
        self, customer_id: UUID, account_hmac: str, bank_code: str
    ) -> PayeeView | None:
        r = (
            await self._s.execute(
                select(t.payees).where(
                    t.payees.c.customer_id == customer_id,
                    t.payees.c.account_number_hmac == account_hmac,
                    t.payees.c.bank_code == bank_code,
                    t.payees.c.status != "DELETED",
                )
            )
        ).first()
        return _payee(r) if r else None

    async def insert(self, row: dict[str, Any]) -> None:
        await self._s.execute(t.payees.insert().values(**row))

    async def get(
        self, customer_id: UUID, payee_id: UUID, *, for_update: bool = False
    ) -> PayeeView | None:
        q = select(t.payees).where(t.payees.c.id == payee_id, t.payees.c.customer_id == customer_id)
        if for_update:
            q = q.with_for_update()
        r = (await self._s.execute(q)).first()
        return _payee(r) if r else None

    async def list_usable(self, customer_id: UUID) -> list[PayeeView]:
        rows = (
            await self._s.execute(
                select(t.payees)
                .where(
                    t.payees.c.customer_id == customer_id,
                    t.payees.c.status.in_(("COOLING", "ACTIVE")),
                )
                .order_by(t.payees.c.display_name)
            )
        ).all()
        return [_payee(r) for r in rows]

    async def set_status(
        self, payee_id: UUID, status: str, now: datetime, *, cooling_until: datetime | None = None
    ) -> None:
        values: dict[str, Any] = {
            "status": status,
            "updated_at": now,
            "version": t.payees.c.version + 1,
        }
        if cooling_until is not None:
            values["cooling_until"] = cooling_until
        if status == "DELETED":
            values["deleted_at"] = now
        await self._s.execute(update(t.payees).where(t.payees.c.id == payee_id).values(**values))

    async def due_for_activation(self, now: datetime, limit: int) -> list[PayeeView]:
        rows = (
            await self._s.execute(
                select(t.payees)
                .where(t.payees.c.status == "COOLING", t.payees.c.cooling_until <= now)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        ).all()
        return [_payee(r) for r in rows]

    async def lookup_internal(self, account_hmac: str) -> tuple[UUID, UUID, str] | None:
        r = (
            await self._s.execute(
                select(t.accounts.c.id, t.accounts.c.customer_id, t.customers_ref.c.display_name)
                .join(t.customers_ref, t.customers_ref.c.customer_id == t.accounts.c.customer_id)
                .where(
                    t.accounts.c.account_number_hmac == account_hmac,
                    t.accounts.c.status == "ACTIVE",
                )
            )
        ).first()
        return (r.id, r.customer_id, r.display_name) if r else None

    async def account_number(self, payee_id: UUID) -> str:
        enc = await self._s.scalar(
            select(t.payees.c.account_number_enc).where(t.payees.c.id == payee_id)
        )
        return self._cipher.decrypt(str(enc), aad=b"payee")


class SqlTransfersRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session

    async def insert(self, row: dict[str, Any]) -> None:
        await self._s.execute(t.transfers.insert().values(**row))

    async def get(
        self, transfer_id: UUID, *, customer_id: UUID | None = None, for_update: bool = False
    ) -> dict[str, Any] | None:
        q = select(t.transfers).where(t.transfers.c.id == transfer_id)
        if customer_id is not None:
            q = q.where(t.transfers.c.customer_id == customer_id)
        if for_update:
            q = q.with_for_update()
        r = (await self._s.execute(q)).mappings().first()
        return dict(r) if r else None

    async def update(self, transfer_id: UUID, values: dict[str, Any]) -> None:
        await self._s.execute(
            update(t.transfers)
            .where(t.transfers.c.id == transfer_id)
            .values(**values, version=t.transfers.c.version + 1)
        )

    async def add_event(
        self,
        transfer_id: UUID,
        from_status: str | None,
        to_status: str,
        reason: str | None,
        actor: str,
        at: datetime,
    ) -> None:
        await self._s.execute(
            t.transfer_events.insert().values(
                id=uuid7(),
                transfer_id=transfer_id,
                from_status=from_status,
                to_status=to_status,
                reason=(reason or None) and reason[:200],
                actor=actor[:64],
                occurred_at=at,
            )
        )

    async def events(self, transfer_id: UUID) -> list[dict[str, Any]]:
        rows = (
            (
                await self._s.execute(
                    select(t.transfer_events)
                    .where(t.transfer_events.c.transfer_id == transfer_id)
                    .order_by(t.transfer_events.c.occurred_at, t.transfer_events.c.id)
                )
            )
            .mappings()
            .all()
        )
        return [dict(r) for r in rows]

    async def list_for_customer(
        self, customer_id: UUID, limit: int, after: tuple[datetime, UUID] | None
    ) -> list[dict[str, Any]]:
        q = select(t.transfers).where(t.transfers.c.customer_id == customer_id)
        if after:
            ts, last = after
            q = q.where(
                or_(
                    t.transfers.c.created_at < ts,
                    and_(t.transfers.c.created_at == ts, t.transfers.c.id < last),
                )
            )
        q = q.order_by(t.transfers.c.created_at.desc(), t.transfers.c.id.desc()).limit(limit)
        return [dict(r) for r in (await self._s.execute(q)).mappings().all()]

    async def usage(
        self, customer_id: UUID, day_start: datetime, payee_id: UUID | None, since_24h: datetime
    ) -> Usage:
        tr = t.transfers
        spent = tr.c.status.notin_(NOT_SPENT)
        row = (
            await self._s.execute(
                select(func.coalesce(func.sum(tr.c.amount_minor), 0), func.count()).where(
                    tr.c.customer_id == customer_id,
                    tr.c.created_at >= day_start,
                    spent,
                    tr.c.type != "OWN",
                )
            )
        ).one()
        payee_sum = 0
        if payee_id is not None:
            payee_sum = int(
                await self._s.scalar(
                    select(func.coalesce(func.sum(tr.c.amount_minor), 0)).where(
                        tr.c.payee_id == payee_id, tr.c.created_at >= since_24h, spent
                    )
                )
                or 0
            )
        return Usage(int(row[0]), int(row[1]), payee_sum)

    async def stale_in_flight(self, older_than: datetime, limit: int) -> list[UUID]:
        rows = await self._s.execute(
            select(t.transfers.c.id)
            .where(
                t.transfers.c.status.in_(("FUNDS_RESERVED", "SENT_TO_NETWORK")),
                t.transfers.c.updated_at < older_than,
            )
            .limit(limit)
        )
        return [r[0] for r in rows]


class SqlLimitsRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session

    async def for_tier(self, tier: str) -> Limits:
        rows = (
            await self._s.execute(
                select(t.limit_policies).where(
                    t.limit_policies.c.tier == tier, t.limit_policies.c.active.is_(True)
                )
            )
        ).all()
        by = {r.limit_type: r for r in rows}
        return Limits(
            per_txn_minor=by["PER_TXN"].amount_minor,
            daily_amount_minor=by["DAILY_AMOUNT"].amount_minor,
            daily_count=int(by["DAILY_COUNT"]._mapping["count"]),
            cooling_payee_24h_minor=by["COOLING_PAYEE_24H"].amount_minor,
            min_amount_minor=by["MIN_AMOUNT"].amount_minor,
        )


class SqlChallengesRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session

    async def insert(self, ch: Challenge) -> None:
        await self._s.execute(
            t.auth_challenges.insert().values(
                id=ch.id,
                customer_id=ch.customer_id,
                purpose=ch.purpose,
                subject_id=ch.subject_id,
                binding_hash=ch.binding_hash,
                code_hash=ch.code_hash,
                attempts=ch.attempts,
                max_attempts=ch.max_attempts,
                resend_count=ch.resend_count,
                last_sent_at=ch.last_sent_at,
                expires_at=ch.expires_at,
                consumed_at=ch.consumed_at,
                created_at=ch.last_sent_at,
            )
        )

    async def get(self, challenge_id: UUID, *, for_update: bool = False) -> Challenge | None:
        q = select(t.auth_challenges).where(t.auth_challenges.c.id == challenge_id)
        if for_update:
            q = q.with_for_update()
        r = (await self._s.execute(q)).first()
        if r is None:
            return None
        return Challenge(
            r.id,
            r.customer_id,
            r.purpose,
            r.subject_id,
            r.binding_hash,
            r.code_hash,
            r.attempts,
            r.max_attempts,
            r.resend_count,
            r.last_sent_at,
            r.expires_at,
            r.consumed_at,
        )

    async def latest_for_subject(
        self, subject_id: UUID, *, for_update: bool = False
    ) -> Challenge | None:
        cid = await self._s.scalar(
            select(t.auth_challenges.c.id)
            .where(t.auth_challenges.c.subject_id == subject_id)
            .order_by(t.auth_challenges.c.created_at.desc())
            .limit(1)
        )
        return await self.get(cid, for_update=for_update) if cid else None

    async def save(self, ch: Challenge) -> None:
        await self._s.execute(
            update(t.auth_challenges)
            .where(t.auth_challenges.c.id == ch.id)
            .values(
                code_hash=ch.code_hash,
                attempts=ch.attempts,
                resend_count=ch.resend_count,
                last_sent_at=ch.last_sent_at,
                expires_at=ch.expires_at,
                consumed_at=ch.consumed_at,
            )
        )


class SqlNotificationsRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session
        self._cipher: EnvelopeCipher = tx.context["cipher"]

    async def insert(
        self,
        customer_id: UUID,
        type_: str,
        title: str,
        body: str,
        related: str | None,
        now: datetime,
    ) -> UUID:
        nid = uuid7()
        await self._s.execute(
            t.notifications.insert().values(
                id=nid,
                customer_id=customer_id,
                type=type_,
                title=title[:120],
                body=body,
                channel="IN_APP",
                related_entity=related,
                created_at=now,
            )
        )
        return nid

    async def list_recent(self, customer_id: UUID, limit: int) -> list[dict[str, Any]]:
        rows = (
            (
                await self._s.execute(
                    select(t.notifications)
                    .where(t.notifications.c.customer_id == customer_id)
                    .order_by(t.notifications.c.created_at.desc())
                    .limit(limit)
                )
            )
            .mappings()
            .all()
        )
        return [dict(r) for r in rows]

    async def mark_read(self, customer_id: UUID, notification_id: UUID, now: datetime) -> bool:
        res = await self._s.execute(
            update(t.notifications)
            .where(
                t.notifications.c.id == notification_id,
                t.notifications.c.customer_id == customer_id,
                t.notifications.c.read_at.is_(None),
            )
            .values(read_at=now)
        )
        return bool(res.rowcount)  # type: ignore[attr-defined]

    async def contact_email(self, customer_id: UUID) -> str | None:
        enc = await self._s.scalar(
            select(t.customer_profile.c.email_enc).where(
                t.customer_profile.c.customer_id == customer_id
            )
        )
        return self._cipher.decrypt(str(enc)) if enc else None


class SqlIdempotencyRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session

    async def get(self, customer_id: UUID, key: str) -> dict[str, Any] | None:
        r = (
            (
                await self._s.execute(
                    select(t.idempotency_records).where(
                        t.idempotency_records.c.customer_id == customer_id,
                        t.idempotency_records.c.key == key,
                    )
                )
            )
            .mappings()
            .first()
        )
        return dict(r) if r else None

    async def save(
        self,
        customer_id: UUID,
        key: str,
        request_hash: str,
        status: int,
        body: Any,
        expires_at: datetime,
        now: datetime,
    ) -> None:
        await self._s.execute(
            pg_insert(t.idempotency_records)
            .values(
                customer_id=customer_id,
                key=key,
                request_hash=request_hash,
                response_status=status,
                response_body=body,
                expires_at=expires_at,
                created_at=now,
            )
            .on_conflict_do_nothing()
        )


SqlTx.register("payees", SqlPayeesRepository)
SqlTx.register("transfers", SqlTransfersRepository)
SqlTx.register("limits", SqlLimitsRepository)
SqlTx.register("challenges", SqlChallengesRepository)
SqlTx.register("notifications", SqlNotificationsRepository)
SqlTx.register("idempotency", SqlIdempotencyRepository)
