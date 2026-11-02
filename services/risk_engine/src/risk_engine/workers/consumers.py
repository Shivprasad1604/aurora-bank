"""Stream consumers: keep online features current; score payee adds and logins asynchronously.

Feature updates are idempotent by construction (keyed by transfer id / timestamps, balances
overwrite), so they need no processed_events row; asynchronous scoring creates assessments and
is de-duplicated through processed_events.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from pbip_common.events import EventEnvelope, Streams
from pbip_common.streams import StreamConsumer, mark_processed

from risk_engine.application.scoring import ScoreRequest
from risk_engine.bootstrap import Container
from risk_engine.infrastructure import tables as t


def _ts(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


class Handler(StreamConsumer):
    def __init__(
        self,
        c: Container,
        stream: str,
        group: str,
        consumer: str,
        fn: Callable[[Container, EventEnvelope], Awaitable[None]],
    ) -> None:
        super().__init__(c.redis, stream, group, consumer)
        self.c = c
        self.fn = fn

    async def handle(self, envelope: EventEnvelope) -> None:
        await self.fn(self.c, envelope)


async def _once(c: Container, envelope: EventEnvelope, consumer: str) -> bool:
    async with c.sessionmaker() as s, s.begin():
        return await mark_processed(s, t.processed_events, envelope.event_id, consumer, c.clock)


async def on_transfer(c: Container, e: EventEnvelope) -> None:
    p = e.payload
    if e.event_type == "TransferStatusChanged" and p["to_status"] == "AUTHORISED":
        # Fail-safe ALLOWs are scored afterwards so they still get an assessment (SPEC 13.5).
        if p.get("risk_decision_source") == "FAILSAFE" and await _once(c, e, "risk-deferred"):
            await c.scoring.score(
                ScoreRequest(
                    subject_type="TRANSFER",
                    subject_id=p["transfer_id"],
                    customer_id=p["customer_id"],
                    amount_minor=int(p["amount"]["amount_minor"]),
                    transfer_type=p.get("type", "EXTERNAL"),
                    payee_id=p.get("payee_id"),
                    occurred_at=datetime.fromisoformat(p["occurred_at"]),
                )
            )
        await c.store.record_outgoing(
            p["customer_id"],
            _ts(p["occurred_at"]),
            int(p["amount"]["amount_minor"]),
            p.get("payee_id"),
            p["transfer_id"],
        )


async def on_ledger(c: Container, e: EventEnvelope) -> None:
    p = e.payload
    if e.event_type == "TransactionPosted":
        await c.store.record_balance(
            p["customer_id"], p["account_id"], int(p["available_after"]["amount_minor"])
        )


async def on_payee(c: Container, e: EventEnvelope) -> None:
    p = e.payload
    if e.event_type != "PayeeAdded":
        return
    await c.store.record_payee(
        p["payee_id"],
        _ts(p["created_at"]),
        p["name_check_result"],
        f"{p['account_number_hmac']}:{p['bank_code']}",
    )
    if await _once(c, e, "risk-async-payee"):
        await c.scoring.score(
            ScoreRequest(
                subject_type="PAYEE_ADD",
                subject_id=p["payee_id"],
                customer_id=p["customer_id"],
                amount_minor=0,
                transfer_type="INTERNAL" if p.get("is_internal") else "EXTERNAL",
                payee_id=p["payee_id"],
                device_id=p.get("device_id"),
            )
        )


async def on_login(c: Container, e: EventEnvelope) -> None:
    p: dict[str, Any] = e.payload
    sub = p.get("keycloak_sub")
    if not sub:
        return
    ts = _ts(p["occurred_at"])
    if e.event_type in ("LoginSucceeded", "DeviceSeen"):
        await c.store.record_login(sub, ts, p.get("device_id"), p.get("city"), True)
    elif e.event_type == "LoginFailed":
        await c.store.record_login(sub, ts, p.get("device_id"), p.get("city"), False)
    elif e.event_type == "PasswordChanged":
        await c.store.record_password_change(sub, ts)
    if e.event_type == "LoginSucceeded" and await _once(c, e, "risk-async-login"):
        await c.scoring.score(
            ScoreRequest(
                subject_type="LOGIN",
                subject_id=str(e.event_id),
                customer_id=sub,
                amount_minor=0,
                transfer_type="INTERNAL",
                device_id=p.get("device_id"),
                city=p.get("city"),
                occurred_at=datetime.fromisoformat(p["occurred_at"]),
            )
        )


async def on_case(c: Container, e: EventEnvelope) -> None:
    """Analyst outcomes become labels (retraining) and payee reputation (feature)."""
    p = e.payload
    if e.event_type == "CaseClosed":
        if not await _once(c, e, "risk-labels"):
            return
        from sqlalchemy.dialects.postgresql import insert

        async with c.sessionmaker() as s, s.begin():
            for tid in p.get("transfer_ids", []):
                await s.execute(
                    insert(t.fraud_labels)
                    .values(
                        entity_id=tid,
                        label=p["outcome"],
                        source="ANALYST",
                        labelled_at=datetime.fromisoformat(p["closed_at"]),
                    )
                    .on_conflict_do_update(
                        index_elements=["entity_id"],
                        set_={"label": p["outcome"], "source": "ANALYST"},
                    )
                )
        for key in p.get("payee_keys", []):
            await c.store.add_reputation_report(key)
    elif e.event_type == "PayeeReported" and await _once(c, e, "risk-reputation"):
        await c.store.add_reputation_report(p["account_key"])


def consumers(c: Container, name: str) -> list[Handler]:
    return [
        Handler(c, Streams.TRANSFERS, "risk-features", name, on_transfer),
        Handler(c, Streams.LEDGER, "risk-features", name, on_ledger),
        Handler(c, Streams.PAYEES, "risk-features", name, on_payee),
        Handler(c, Streams.LOGINS, "risk-features", name, on_login),
        Handler(c, Streams.CASES, "risk-features", name, on_case),
    ]
