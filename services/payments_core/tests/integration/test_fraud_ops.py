"""UC-10 fraud alert management, end to end through the outbox and the alert consumer."""

import time
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from payments_core.bootstrap import Container
from payments_core.infrastructure import tables as t
from payments_core.workers.consumers import AlertRaiser, AuditWriter
from pbip_common.events import EventEnvelope, Streams
from pbip_common.outbox import OutboxRelay
from pbip_common.testing import TokenIssuer
from sqlalchemy import text

pytestmark = pytest.mark.integration
AURA = "AURA0000001"
ANA, ALEX, SAM, SARA = (str(uuid.uuid4()) for _ in range(4))


def idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def staff(issuer: TokenIssuer, sub: str, role: str) -> dict[str, str]:
    return issuer.headers(sub=sub, roles=[role], username=f"{role.lower()}-{sub[:4]}")


async def otp_for(c: Container, customer_id: Any, purpose: str) -> str:
    items = await c.dev_inbox.list(str(customer_id))
    return str(next(i["code"] for i in items if i["purpose"] == purpose))


async def pump(c: Container) -> None:
    """Outbox → streams → alert consumer (what the workers do continuously)."""
    await OutboxRelay(t.outbox, c.sessionmaker, c.redis, c.clock, "pc").run_once()
    for stream in (Streams.TRANSFERS, Streams.ASSESSMENTS):
        raiser = AlertRaiser(c, stream)
        await raiser.ensure_group()
        while await raiser.poll_once(block_ms=10):
            pass


async def held_transfer(
    client: httpx.AsyncClient,
    c: Container,
    opener,
    issuer: TokenIssuer,
    risk,
    score: int,
    amount: int = 50_000_00,
) -> dict[str, Any]:
    me = await opener(5_00_000_00, name="Priya Nair")
    friend = await opener(0, name="Rahul Mehta")
    h = issuer.headers(sub=str(me.customer_id))
    r = await client.post(
        "/v1/payees",
        headers={**h, **idem()},
        json={
            "display_name": "Rahul Mehta",
            "account_number": friend.account_number,
            "bank_code": AURA,
        },
    )
    pid = r.json()["payee_id"]
    await client.post(
        f"/v1/payees/{pid}/confirm",
        headers={**h, **idem()},
        json={"otp": await otp_for(c, me.customer_id, "PAYEE_ADD")},
    )
    c.clock.advance(timedelta(hours=25))  # type: ignore[attr-defined]  # past cooling
    risk.rule = lambda req: score
    tr = (
        await client.post(
            "/v1/transfers",
            headers={**h, **idem()},
            json={
                "source_account_id": str(me.account_id),
                "payee_id": pid,
                "amount": {"amount_minor": amount, "currency": "INR"},
            },
        )
    ).json()
    r = await client.post(
        f"/v1/transfers/{tr['id']}/confirm",
        headers={**h, **idem()},
        json={"otp": await otp_for(c, me.customer_id, "TRANSFER_CONFIRM")},
    )
    assert r.json()["status"] == "HELD", r.text
    await pump(c)
    alerts = (await client.get("/v1/alerts", headers=h)).json()["items"]
    assert len(alerts) == 1
    return {"me": me, "friend": friend, "h": h, "transfer": tr, "alert": alerts[0]}


@pytest.mark.ac("UC10-AC1")
async def test_not_me_freezes_within_5s_and_escalates(
    client, container, opener, issuer, risk
) -> None:
    w = await held_transfer(client, container, opener, issuer, risk, 650)
    assert w["alert"]["priority"] == "MEDIUM"
    started = time.perf_counter()
    r = await client.post(
        f"/v1/alerts/{w['alert']['id']}/respond", headers=w["h"], json={"response": "NOT_ME"}
    )
    assert r.json()["outcome"] == "FROZEN"
    async with container.engine.connect() as conn:
        frozen = await conn.scalar(
            text("SELECT outgoing_frozen FROM payments.customers_ref WHERE customer_id = :c"),
            {"c": w["me"].customer_id},
        )
    assert frozen is True and time.perf_counter() - started < 5
    assert (await client.get("/v1/alerts", headers=w["h"])).json()["items"][0][
        "priority"
    ] == "CRITICAL"
    r = await client.post(
        "/v1/transfers",
        headers={**w["h"], **idem()},
        json={
            "source_account_id": str(w["me"].account_id),
            "payee_id": w["transfer"]["payee_id"],
            "amount": {"amount_minor": 100_00, "currency": "INR"},
        },
    )
    assert r.json()["code"] == "ACCOUNT_FROZEN"


@pytest.mark.ac("UC10-AC2")
async def test_confirm_releases_only_below_750(client, container, opener, issuer, risk) -> None:
    low = await held_transfer(client, container, opener, issuer, risk, 650)
    r = await client.post(
        f"/v1/alerts/{low['alert']['id']}/respond", headers=low["h"], json={"response": "CONFIRMED"}
    )
    assert r.json()["outcome"] == "RELEASED"
    t_low = (await client.get(f"/v1/transfers/{low['transfer']['id']}", headers=low["h"])).json()
    assert t_low["status"] == "COMPLETED"

    high = await held_transfer(client, container, opener, issuer, risk, 800)
    assert high["alert"]["priority"] == "HIGH"
    r = await client.post(
        f"/v1/alerts/{high['alert']['id']}/respond",
        headers=high["h"],
        json={"response": "CONFIRMED"},
    )
    assert r.json()["outcome"] == "RECORDED"
    t_high = (await client.get(f"/v1/transfers/{high['transfer']['id']}", headers=high["h"])).json()
    assert t_high["status"] == "HELD"  # stays with the analyst


@pytest.mark.ac("UC10-AC3")
async def test_sla_breach_escalates(client, container, opener, issuer, risk) -> None:
    w = await held_transfer(client, container, opener, issuer, risk, 650)  # MEDIUM: 4 h pickup
    assert await container.fraud_ops.check_slas() == 0
    container.clock.advance(timedelta(hours=4, minutes=1))  # type: ignore[attr-defined]
    assert await container.fraud_ops.check_slas() == 1
    assert await container.fraud_ops.check_slas() == 0  # escalated once
    q = (await client.get("/v1/ops/alerts", headers=staff(issuer, SAM, "FRAUD_SUPERVISOR"))).json()[
        "items"
    ]
    a = next(x for x in q if x["id"] == w["alert"]["id"])
    assert a["queue"] == "supervisor" and a["escalated_at"] and a["sla_state"] == "BREACHED"
    async with container.engine.connect() as conn:
        n = await conn.scalar(
            text("SELECT count(*) FROM payments.outbox WHERE event_type = 'SlaBreached'")
        )
    assert n == 1
    # Analysts no longer see it in their queue; it now sits with supervisors.
    analyst_q = (
        await client.get("/v1/ops/alerts", headers=staff(issuer, ANA, "FRAUD_ANALYST"))
    ).json()["items"]
    assert all(x["id"] != w["alert"]["id"] for x in analyst_q)


@pytest.mark.ac("UC10-AC4")
async def test_queue_scoping_and_high_value_close_needs_other_supervisor(
    client,
    container,
    opener,
    issuer,
    risk,
) -> None:
    w = await held_transfer(client, container, opener, issuer, risk, 700, amount=1_50_000_00)
    ana = staff(issuer, ANA, "FRAUD_ANALYST")
    alex = staff(issuer, ALEX, "FRAUD_ANALYST")
    r = await client.post(f"/v1/ops/alerts/{w['alert']['id']}/assign", headers=ana)
    case_id = r.json()["case_id"]
    assert all(
        x["id"] != w["alert"]["id"]
        for x in (await client.get("/v1/ops/alerts", headers=alex)).json()["items"]
    )
    assert (await client.get(f"/v1/ops/cases/{case_id}", headers=alex)).status_code == 404
    view = (await client.get(f"/v1/ops/cases/{case_id}", headers=ana)).json()
    assert view["customer"]["masked_name"] == "P. N."
    assert "Priya" not in str(view)
    r = await client.post(
        f"/v1/ops/cases/{case_id}/close",
        headers=ana,
        json={"outcome": "SCAM_APP", "notes": "Safe-account scam"},
    )
    assert r.json()["status"] == "PENDING_APPROVAL"
    approvals = (
        await client.get("/v1/ops/approvals", headers=staff(issuer, SAM, "FRAUD_SUPERVISOR"))
    ).json()["items"]
    aid = next(a["id"] for a in approvals if a["kind"] == "CASE_CLOSE")
    assert (await client.post(f"/v1/ops/approvals/{aid}/approve", headers=ana)).status_code == 403
    same = await client.post(
        f"/v1/ops/approvals/{aid}/approve", headers=staff(issuer, ANA, "FRAUD_SUPERVISOR")
    )
    assert same.json()["code"] == "MAKER_CHECKER"
    ok = await client.post(
        f"/v1/ops/approvals/{aid}/approve", headers=staff(issuer, SAM, "FRAUD_SUPERVISOR")
    )
    assert ok.json()["status"] == "APPROVED"
    view = (await client.get(f"/v1/ops/cases/{case_id}", headers=ana)).json()
    assert view["case"]["status"] == "CLOSED" and view["case"]["approved_by"] == SAM


@pytest.mark.ac("UC10-AC5")
@pytest.mark.ac("UC10-AC6")
async def test_actions_labels_timeline_and_audit(client, container, opener, issuer, risk) -> None:
    w = await held_transfer(client, container, opener, issuer, risk, 650)
    ana = staff(issuer, ANA, "FRAUD_ANALYST")
    case_id = (await client.post(f"/v1/ops/alerts/{w['alert']['id']}/assign", headers=ana)).json()[
        "case_id"
    ]
    tid = w["transfer"]["id"]
    await client.post(
        f"/v1/ops/cases/{case_id}/notes",
        headers=ana,
        json={"text": "Customer says a 'bank officer' called"},
    )
    for action, params in (
        ("REJECT_PAYMENT", {"transfer_id": tid}),
        ("BLOCK_PAYEE", {"transfer_id": tid}),
        ("FREEZE", {}),
    ):
        r = await client.post(
            f"/v1/ops/cases/{case_id}/actions",
            headers={**ana, **idem()},
            json={"action": action, "params": params},
        )
        assert r.json()["status"] == "EXECUTED", r.text
    unfreeze = await client.post(
        f"/v1/ops/cases/{case_id}/actions",
        headers={**ana, **idem()},
        json={"action": "UNFREEZE", "params": {}},
    )
    assert unfreeze.status_code == 403  # analysts cannot unfreeze
    t_now = (await client.get(f"/v1/transfers/{tid}", headers=w["h"])).json()
    assert t_now["status"] == "CANCELLED" and t_now["failure_code"] == "REJECTED_BY_FRAUD_OPS"
    # Reimbursement: maker-checker, journal from FRAUD_WRITE_OFF.
    r = await client.post(
        f"/v1/ops/cases/{case_id}/actions",
        headers={**ana, **idem()},
        json={"action": "REIMBURSE", "params": {"amount_minor": 10_000_00}},
    )
    assert r.json()["status"] == "PENDING_APPROVAL"
    sam = staff(issuer, SAM, "FRAUD_SUPERVISOR")
    aid = next(
        a["id"]
        for a in (await client.get("/v1/ops/approvals", headers=sam)).json()["items"]
        if a["kind"] == "REIMBURSE"
    )
    assert (await client.post(f"/v1/ops/approvals/{aid}/approve", headers=sam)).status_code == 200
    async with container.engine.connect() as conn:
        j = await conn.scalar(
            text("SELECT count(*) FROM payments.journals WHERE type = 'REIMBURSEMENT'")
        )
    assert j == 1
    r = await client.post(
        f"/v1/ops/cases/{case_id}/close",
        headers=ana,
        json={"outcome": "SCAM_APP", "notes": "confirmed scam"},
    )
    assert r.json()["status"] == "CLOSED"
    async with container.engine.connect() as conn:
        label = (
            await conn.execute(
                text("SELECT label, source FROM fraud_ops.fraud_labels WHERE entity_id = :t"),
                {"t": tid},
            )
        ).one()
        rep = await conn.scalar(text("SELECT confirmed_reports FROM fraud_ops.payee_reputation"))
    assert tuple(label) == ("SCAM_APP", "ANALYST") and rep == 2  # block + scam outcome
    closed = [e for e in await _events(container) if e.event_type == "CaseClosed"]
    assert closed and closed[0].payload["transfer_ids"] == [tid]
    # Timeline and audit log both contain every action.
    view = (await client.get(f"/v1/ops/cases/{case_id}", headers=ana)).json()
    types = [e["type"] for e in view["timeline"]]
    for expected in (
        "CASE_OPENED",
        "ALERT_RAISED",
        "ASSIGNED",
        "NOTE_ADDED",
        "ACTION_EXECUTED",
        "ACTION_REQUESTED",
        "APPROVAL_APPROVED",
        "CLOSED",
    ):
        assert expected in types
    writer = AuditWriter(container)
    await writer.ensure_group()
    while await writer.poll_once(block_ms=10):
        pass
    from pbip_common.auth import Principal, Role

    audit = await container.audit.search(
        Principal("c", frozenset({Role.COMPLIANCE_OFFICER})), "CASE", case_id, None, 50, None
    )
    actions = {a["action"] for a in audit}
    assert {
        "CASE_ASSIGNED",
        "CASE_NOTE_ADDED",
        "CASE_ACTION_EXECUTED",
        "CASE_CLOSED",
        "CASE_APPROVAL_APPROVED",
    } <= actions


async def _events(c: Container) -> list[EventEnvelope]:
    await OutboxRelay(t.outbox, c.sessionmaker, c.redis, c.clock, "pc").run_once()
    return [EventEnvelope.from_stream_fields(f) for _, f in await c.redis.xrange(Streams.CASES)]


async def test_reveal_is_audited_and_customer_isolation(
    client, container, opener, issuer, risk
) -> None:
    w = await held_transfer(client, container, opener, issuer, risk, 650)
    ana = staff(issuer, ANA, "FRAUD_ANALYST")
    r = await client.post(
        f"/v1/ops/customers/{w['me'].customer_id}/reveal",
        headers=ana,
        json={"reason": "Calling the customer about case"},
    )
    assert r.json()["display_name"] == "Priya Nair" and "@example.com" in r.json()["email"]
    assert (
        await client.post(
            f"/v1/ops/customers/{w['me'].customer_id}/reveal", headers=ana, json={"reason": "short"}
        )
    ).status_code == 422
    other = issuer.headers(sub=str((await opener(0)).customer_id))
    assert (
        await client.post(
            f"/v1/alerts/{w['alert']['id']}/respond", headers=other, json={"response": "NOT_ME"}
        )
    ).status_code == 404
    assert (await client.get("/v1/ops/alerts", headers=w["h"])).status_code == 403
    await OutboxRelay(
        t.outbox, container.sessionmaker, container.redis, container.clock, "pc"
    ).run_once()
    audits = [
        EventEnvelope.from_stream_fields(f).payload
        for _, f in await container.redis.xrange(Streams.AUDIT)
    ]
    assert any(a["action"] == "STAFF_PII_REVEAL" and a["reason"] for a in audits)


async def test_duplicate_source_event_creates_one_alert(container) -> None:
    eid = uuid.uuid4()
    cust = uuid.uuid4()
    async with container.uow() as tx:
        await tx.repo("onboarding").create_customer(cust, str(cust), "X Y")
    for _ in range(3):
        await container.fraud_ops.raise_alert(
            eid,
            cust,
            subject_type="LOGIN",
            band="HOLD",
            score=700,
            reasons=[],
            transfer_id=None,
            assessment_id=None,
            amount_minor=0,
        )
    async with container.engine.connect() as conn:
        assert await conn.scalar(text("SELECT count(*) FROM fraud_ops.alerts")) == 1


async def test_queue_items_carry_money_objects(client, container, opener, issuer, risk) -> None:
    """The staff queue renders amounts from `{amount_minor, currency}` (contract QueueItem)."""
    await held_transfer(client, container, opener, issuer, risk, 650)
    items = (
        await client.get("/v1/ops/alerts", headers=staff(issuer, SAM, "FRAUD_SUPERVISOR"))
    ).json()["items"]
    assert items
    for a in items:
        assert set(a["amount"]) == {"amount_minor", "currency"}
        assert isinstance(a["amount"]["amount_minor"], int) and a["amount"]["currency"] == "INR"
        assert a["sla_state"] in ("GREEN", "AMBER", "BREACHED")


async def test_payment_action_without_transfer_id_is_a_problem_not_a_500(
    client, container, opener, issuer, risk
) -> None:
    w = await held_transfer(client, container, opener, issuer, risk, 650)
    ana = staff(issuer, ANA, "FRAUD_ANALYST")
    case_id = (await client.post(f"/v1/ops/alerts/{w['alert']['id']}/assign", headers=ana)).json()[
        "case_id"
    ]
    for params in ({}, {"transfer_id": "not-a-uuid"}):
        r = await client.post(
            f"/v1/ops/cases/{case_id}/actions",
            headers={**ana, **idem()},
            json={"action": "RELEASE_PAYMENT", "params": params},
        )
        assert r.status_code == 422, r.text
        assert r.headers["content-type"].startswith("application/problem+json")
    released = await client.post(
        f"/v1/ops/cases/{case_id}/actions",
        headers={**ana, **idem()},
        json={"action": "RELEASE_PAYMENT", "params": {"transfer_id": w["transfer"]["id"]}},
    )
    assert released.json()["status"] == "EXECUTED", released.text
