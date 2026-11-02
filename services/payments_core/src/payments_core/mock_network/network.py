"""Mock network: name look-up, payment intake, behaviour config and settlement with callbacks."""

from __future__ import annotations

import hashlib
import hmac
import json
import random
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import structlog
from pbip_common.clock import Clock
from pbip_common.crypto import EnvelopeCipher, hmac_hex
from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, Text, select, update
from sqlalchemy.dialects.postgresql import BIGINT, BOOLEAN, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = structlog.get_logger(__name__)
_md = MetaData()
external_accounts = Table(
    "external_accounts",
    _md,
    Column("bank_code", String(11), primary_key=True),
    Column("account_number_hmac", String(64), primary_key=True),
    Column("account_number_enc", Text),
    Column("holder_name", String(120)),
    Column("status", String(10)),
    Column("is_mule", BOOLEAN),
    schema="network",
)
payments = Table(
    "network_payments",
    _md,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("network_ref", String(64)),
    Column("originator_ref", String(64)),
    Column("amount_minor", BIGINT),
    Column("bank_code", String(11)),
    Column("account_number_hmac", String(64)),
    Column("status", String(10)),
    Column("planned_outcome", String(10)),
    Column("settle_at", DateTime(timezone=True)),
    Column("callback_url", Text),
    Column("callback_attempts", Integer),
    Column("callback_delivered_at", DateTime(timezone=True)),
    Column("reject_reason", String(60)),
    Column("received_at", DateTime(timezone=True)),
    Column("settled_at", DateTime(timezone=True)),
    schema="network",
)

BEHAVIOUR_KEY = "mocknet:behaviour"


@dataclass
class Behaviour:
    settle_delay_min_s: float = 2.0
    settle_delay_max_s: float = 15.0
    reject_rate: float = 0.02
    timeout_rate: float = 0.01
    forced: dict[str, str] = field(default_factory=dict)  # account_number → outcome


def sign(secret: bytes, body: bytes) -> str:
    return hmac.new(secret, body, hashlib.sha256).hexdigest()


class MockNetwork:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        redis: Any,
        clock: Clock,
        cipher: EnvelopeCipher,
        hmac_key: bytes,
        callback_secret: bytes,
        http: httpx.AsyncClient | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._sm = sessionmaker
        self._redis = redis
        self._clock = clock
        self._cipher = cipher
        self._hmac_key = hmac_key
        self._secret = callback_secret
        self._http = http or httpx.AsyncClient(timeout=5)
        self._rng = rng or random.Random()  # noqa: S311 — simulation, not security

    def _acct_hmac(self, number: str) -> str:
        return hmac_hex(self._hmac_key, f"acct:{number}")

    async def behaviour(self) -> Behaviour:
        raw = await self._redis.get(BEHAVIOUR_KEY)
        return Behaviour(**json.loads(raw)) if raw else Behaviour()

    async def set_behaviour(self, changes: dict[str, Any]) -> Behaviour:
        b = asdict(await self.behaviour())
        forced = changes.pop("forced", None)
        b.update({k: v for k, v in changes.items() if v is not None})
        if forced is not None:
            b["forced"] = {**b["forced"], **forced}
        await self._redis.set(BEHAVIOUR_KEY, json.dumps(b))
        return Behaviour(**b)

    async def name_lookup(self, bank_code: str, account_number: str) -> str | None:
        async with self._sm() as s:
            name = await s.scalar(
                select(external_accounts.c.holder_name).where(
                    external_accounts.c.bank_code == bank_code,
                    external_accounts.c.account_number_hmac == self._acct_hmac(account_number),
                    external_accounts.c.status == "ACTIVE",
                )
            )
        return str(name) if name else None

    async def register_account(
        self, bank_code: str, account_number: str, holder: str, is_mule: bool = False
    ) -> None:
        from sqlalchemy.dialects.postgresql import insert

        async with self._sm() as s, s.begin():
            await s.execute(
                insert(external_accounts)
                .values(
                    bank_code=bank_code,
                    account_number_hmac=self._acct_hmac(account_number),
                    account_number_enc=self._cipher.encrypt(account_number, aad=b"network"),
                    holder_name=holder,
                    status="ACTIVE",
                    is_mule=is_mule,
                )
                .on_conflict_do_nothing()
            )

    async def submit(
        self,
        originator_ref: str,
        amount_minor: int,
        bank_code: str,
        account_number: str,
        callback_url: str,
    ) -> dict[str, Any]:
        """Idempotent on originator_ref."""
        async with self._sm() as s, s.begin():
            existing = (
                (
                    await s.execute(
                        select(payments).where(payments.c.originator_ref == originator_ref)
                    )
                )
                .mappings()
                .first()
            )
            if existing:
                return _public(dict(existing))
            b = await self.behaviour()
            now = self._clock.now()
            known = await s.scalar(
                select(external_accounts.c.status).where(
                    external_accounts.c.bank_code == bank_code,
                    external_accounts.c.account_number_hmac == self._acct_hmac(account_number),
                )
            )
            r = self._rng.random()
            outcome = b.forced.get(account_number) or (
                "TIMEOUT"
                if r < b.timeout_rate
                else "REJECTED"
                if r < b.timeout_rate + b.reject_rate
                else "SETTLED"
            )
            reason = None
            if known is None and outcome == "SETTLED":
                outcome, reason = "REJECTED", "ACCOUNT_NOT_FOUND"
            elif outcome == "REJECTED":
                reason = "BENEFICIARY_BANK_REJECTED"
            delay = self._rng.uniform(
                b.settle_delay_min_s, max(b.settle_delay_min_s, b.settle_delay_max_s)
            )
            row = {
                "id": uuid4(),
                "network_ref": f"NET{uuid4().hex[:20].upper()}",
                "originator_ref": originator_ref,
                "amount_minor": amount_minor,
                "bank_code": bank_code,
                "account_number_hmac": self._acct_hmac(account_number),
                "status": "RECEIVED",
                "planned_outcome": outcome,
                "settle_at": now + timedelta(seconds=delay),
                "callback_url": callback_url,
                "callback_attempts": 0,
                "reject_reason": reason,
                "received_at": now,
            }
            await s.execute(payments.insert().values(**row))
            return _public(row)

    async def get(self, network_ref: str) -> dict[str, Any] | None:
        async with self._sm() as s:
            r = (
                (await s.execute(select(payments).where(payments.c.network_ref == network_ref)))
                .mappings()
                .first()
            )
        return _public(dict(r)) if r else None

    async def settle_due(self, now: datetime | None = None) -> int:
        """Decide due payments (TIMEOUT ones never settle), then deliver callbacks."""
        now = now or self._clock.now()
        async with self._sm() as s, s.begin():
            rows = (
                (
                    await s.execute(
                        select(payments)
                        .where(
                            payments.c.status == "RECEIVED",
                            payments.c.settle_at <= now,
                            payments.c.planned_outcome != "TIMEOUT",
                        )
                        .limit(200)
                        .with_for_update(skip_locked=True)
                    )
                )
                .mappings()
                .all()
            )
            for r in rows:
                await s.execute(
                    update(payments)
                    .where(payments.c.id == r["id"])
                    .values(status=r["planned_outcome"], settled_at=now)
                )
        await self.deliver_callbacks()
        return len(rows)

    async def deliver_callbacks(self) -> int:
        async with self._sm() as s:
            pending = (
                (
                    await s.execute(
                        select(payments)
                        .where(
                            payments.c.status.in_(("SETTLED", "REJECTED")),
                            payments.c.callback_delivered_at.is_(None),
                            payments.c.callback_attempts < 20,
                        )
                        .limit(200)
                    )
                )
                .mappings()
                .all()
            )
        delivered = 0
        for r in pending:
            body = json.dumps(
                {
                    "network_ref": r["network_ref"],
                    "originator_ref": r["originator_ref"],
                    "status": r["status"],
                    "reject_reason": r["reject_reason"],
                }
            ).encode()
            ok = False
            try:
                resp = await self._http.post(
                    r["callback_url"],
                    content=body,
                    headers={
                        "Content-Type": "application/json",
                        "X-Signature": sign(self._secret, body),
                    },
                )
                ok = resp.status_code < 300
            except httpx.HTTPError:
                log.warning("network_callback_failed", network_ref=r["network_ref"])
            async with self._sm() as s, s.begin():
                await s.execute(
                    update(payments)
                    .where(payments.c.id == r["id"])
                    .values(
                        callback_attempts=payments.c.callback_attempts + 1,
                        callback_delivered_at=self._clock.now() if ok else None,
                    )
                )
            delivered += int(ok)
        return delivered


def _public(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "network_ref": row["network_ref"],
        "originator_ref": row["originator_ref"],
        "status": row["status"],
        "reject_reason": row["reject_reason"] if row["status"] == "REJECTED" else None,
        "received_at": row["received_at"].isoformat(),
        "settled_at": row["settled_at"].isoformat() if row.get("settled_at") else None,
    }
