"""UC-04 transfers: idempotency, concurrency, OTP binding, cooling cap, external saga, freeze."""

import asyncio
import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from payments_core.bootstrap import Container
from payments_core.domain.risk import RiskRequest
from pbip_common.testing import TokenIssuer
from sqlalchemy import text

pytestmark = pytest.mark.integration
AURA, NOVA = "AURA0000001", "NOVA0001234"


def idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def otp_for(c: Container, customer_id: Any, purpose: str) -> str:
    items = await c.dev_inbox.list(str(customer_id))
    return str(next(i["code"] for i in items if i["purpose"] == purpose))


async def payee(
    client: httpx.AsyncClient,
    c: Container,
    h: dict[str, str],
    customer_id: Any,
    name: str,
    number: str,
    bank: str = AURA,
) -> str:
    r = await client.post(
        "/v1/payees",
        headers={**h, **idem()},
        json={"display_name": name, "account_number": number, "bank_code": bank},
    )
    assert r.status_code == 201, r.text
    pid = r.json()["payee_id"]
    r = await client.post(
        f"/v1/payees/{pid}/confirm",
        headers={**h, **idem()},
        json={"otp": await otp_for(c, customer_id, "PAYEE_ADD")},
    )
    assert r.status_code == 200, r.text
    return str(pid)


def body(src: Any, amount: int, payee_id: str | None = None, dest: Any = None) -> dict[str, Any]:
    b: dict[str, Any] = {
        "source_account_id": str(src),
        "amount": {"amount_minor": amount, "currency": "INR"},
        "reference": "test",
    }
    if payee_id:
        b["payee_id"] = payee_id
    if dest:
        b["destination_account_id"] = str(dest)
    return b


async def balance(c: Container, ledger_id: Any) -> tuple[int, int]:
    async with c.uow() as tx:
        b = (await tx.ledger.lock_balances([ledger_id]))[ledger_id]
    return b.ledger_minor, b.available_minor


@pytest.fixture
async def world(client: httpx.AsyncClient, container: Container, opener, issuer: TokenIssuer):
    me = await opener(3_00_000_00, name="Asha Verma")
    friend = await opener(0, name="Rahul Mehta")
    h = issuer.headers(sub=str(me.customer_id))
    pid = await payee(client, container, h, me.customer_id, "Rahul Mehta", friend.account_number)
    return me, friend, h, pid


async def test_internal_transfer_end_to_end(client, container, world) -> None:
    me, friend, h, pid = world
    r = await client.post(
        "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 25_000_00, pid)
    )
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["type"] == "INTERNAL" and t["status"] == "AWAITING_AUTH" and t["next_action"] == "OTP"
    assert t["fee"]["amount_minor"] == 0
    code = await otp_for(container, me.customer_id, "TRANSFER_CONFIRM")
    r = await client.post(
        f"/v1/transfers/{t['id']}/confirm", headers={**h, **idem()}, json={"otp": code}
    )
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["status"] == "COMPLETED"
    assert [e["to_status"] for e in done["events"]] == [
        "INITIATED",
        "RISK_SCORED",
        "AWAITING_AUTH",
        "AUTHORISED",
        "POSTED",
        "COMPLETED",
    ]
    assert await balance(container, me.ledger_account_id) == (2_75_000_00, 2_75_000_00)
    assert await balance(container, friend.ledger_account_id) == (25_000_00, 25_000_00)


async def test_own_account_transfer_needs_no_otp(client, container, opener, issuer) -> None:
    me = await opener(10_000_00)
    savings = await opener(0, customer_id=me.customer_id)
    h = issuer.headers(sub=str(me.customer_id))
    t = (
        await client.post(
            "/v1/transfers",
            headers={**h, **idem()},
            json=body(me.account_id, 1_000_00, dest=savings.account_id),
        )
    ).json()
    assert t["type"] == "OWN" and t["next_action"] == "CONFIRM"
    r = await client.post(f"/v1/transfers/{t['id']}/confirm", headers={**h, **idem()}, json={})
    assert r.json()["status"] == "COMPLETED"


@pytest.mark.ac("UC04-AC1")
async def test_50_concurrent_creates_same_key(client, container, world) -> None:
    me, _, h, pid = world
    key = {"Idempotency-Key": "same-key-0001"}
    b = body(me.account_id, 1_000_00, pid)
    responses = await asyncio.gather(
        *(client.post("/v1/transfers", headers={**h, **key}, json=b) for _ in range(50))
    )
    assert {r.status_code for r in responses} == {201}
    assert len({r.text for r in responses}) == 1  # identical bodies
    async with container.engine.connect() as conn:
        n = await conn.scalar(text("SELECT count(*) FROM payments.transfers"))
    assert n == 1
    other = await client.post(
        "/v1/transfers", headers={**h, **key}, json=body(me.account_id, 2_000_00, pid)
    )
    assert other.status_code == 409 and other.json()["code"] == "IDEMPOTENCY_MISMATCH"


@pytest.mark.ac("UC04-AC2")
async def test_50_concurrent_confirms_one_journal(client, container, world) -> None:
    me, friend, h, pid = world
    t = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 5_000_00, pid)
        )
    ).json()
    code = await otp_for(container, me.customer_id, "TRANSFER_CONFIRM")
    responses = await asyncio.gather(
        *(
            client.post(
                f"/v1/transfers/{t['id']}/confirm", headers={**h, **idem()}, json={"otp": code}
            )
            for _ in range(50)
        )
    )
    assert {r.status_code for r in responses} == {200}
    assert {r.json()["status"] for r in responses} == {"COMPLETED"}
    async with container.engine.connect() as conn:
        journals = await conn.scalar(
            text("SELECT count(*) FROM payments.journals WHERE transfer_id = :t"), {"t": t["id"]}
        )
    assert journals == 1
    assert (await balance(container, friend.ledger_account_id))[0] == 5_000_00


@pytest.mark.ac("UC04-AC5")
async def test_otp_bound_to_transfer_attempts_and_expiry(client, container, world) -> None:
    me, _, h, pid = world
    a = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 1_000_00, pid)
        )
    ).json()
    code_a = await otp_for(container, me.customer_id, "TRANSFER_CONFIRM")
    b = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 9_000_00, pid)
        )
    ).json()
    # A's code cannot confirm B (different transfer id and amount binding).
    r = await client.post(
        f"/v1/transfers/{b['id']}/confirm", headers={**h, **idem()}, json={"otp": code_a}
    )
    assert r.json()["code"] == "OTP_INVALID"
    for expected in ("OTP_INVALID", "OTP_ATTEMPTS_EXCEEDED"):
        r = await client.post(
            f"/v1/transfers/{b['id']}/confirm", headers={**h, **idem()}, json={"otp": code_a}
        )
        assert r.json()["code"] == expected
    assert (await client.get(f"/v1/transfers/{b['id']}", headers=h)).json()["status"] == "CANCELLED"
    # Expiry: 5 minutes.
    container.clock.advance(timedelta(minutes=5, seconds=1))  # type: ignore[attr-defined]
    r = await client.post(
        f"/v1/transfers/{a['id']}/confirm", headers={**h, **idem()}, json={"otp": code_a}
    )
    assert r.json()["code"] == "OTP_EXPIRED"


@pytest.mark.ac("UC05-AC3")
async def test_cooling_payee_cap(client, container, world) -> None:
    me, _, h, pid = world
    first = await client.post(
        "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 40_000_00, pid)
    )
    assert first.status_code == 201
    over = await client.post(
        "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 10_000_01, pid)
    )
    assert over.status_code == 422 and over.json()["code"] == "PAYEE_COOLING_LIMIT"
    # After 24 h the payee is active and the cap no longer applies.
    container.clock.advance(timedelta(hours=24, minutes=1))  # type: ignore[attr-defined]
    ok = await client.post(
        "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 60_000_00, pid)
    )
    assert ok.status_code == 201, ok.text


async def test_limits(client, world) -> None:
    me, _, h, pid = world
    r = await client.post(
        "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 2_00_000_01, pid)
    )
    assert r.json()["code"] == "LIMIT_EXCEEDED" and r.json()["limit"] == "PER_TXN"
    r = await client.post(
        "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 99, pid)
    )
    assert r.json()["code"] == "AMOUNT_TOO_SMALL"


@pytest.mark.ac("UC04-AC8")
async def test_frozen_customer_cannot_create(client, container, world, admin_engine) -> None:
    me, _, h, pid = world
    async with admin_engine.connect() as conn:
        await conn.execute(
            text("UPDATE payments.customers_ref SET outgoing_frozen = true WHERE customer_id = :c"),
            {"c": me.customer_id},
        )
    r = await client.post(
        "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 1_000_00, pid)
    )
    assert r.status_code == 403 and r.json()["code"] == "ACCOUNT_FROZEN"


@pytest.mark.ac("UC04-AC9")
async def test_float_amount_rejected(client, world) -> None:
    me, _, h, pid = world
    b = body(me.account_id, 100, pid)
    b["amount"]["amount_minor"] = 1000.5
    r = await client.post("/v1/transfers", headers={**h, **idem()}, json=b)
    assert r.status_code == 422 and r.json()["code"] == "VALIDATION_FAILED"
    b["amount"]["amount_minor"] = "1000"
    assert (await client.post("/v1/transfers", headers={**h, **idem()}, json=b)).status_code == 422


async def _external(client, container, opener, issuer, number: str, outcome: str):
    me = await opener(1_00_000_00)
    net = container.extras["mock_network"]
    await net.register_account(NOVA, number, "Meera Iyer")
    await net.set_behaviour(
        {"settle_delay_min_s": 0, "settle_delay_max_s": 0, "forced": {number: outcome}}
    )
    h = issuer.headers(sub=str(me.customer_id))
    pid = await payee(client, container, h, me.customer_id, "Meera Iyer", number, NOVA)
    t = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 12_000_00, pid)
        )
    ).json()
    assert t["fee"]["amount_minor"] == 500 and t["tax"]["amount_minor"] == 90
    r = await client.post(
        f"/v1/transfers/{t['id']}/confirm",
        headers={**h, **idem()},
        json={"otp": await otp_for(container, me.customer_id, "TRANSFER_CONFIRM")},
    )
    assert r.json()["status"] == "FUNDS_RESERVED"
    assert await balance(container, me.ledger_account_id) == (1_00_000_00, 1_00_000_00 - 12_005_90)
    await container.transfers.send_external(uuid.UUID(t["id"]))
    return me, h, t, net


async def test_external_transfer_settles_with_fee(client, container, opener, issuer) -> None:
    me, h, t, net = await _external(client, container, opener, issuer, "987654321000", "SETTLED")
    container.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
    assert await net.settle_due() == 1
    done = (await client.get(f"/v1/transfers/{t['id']}", headers=h)).json()
    assert done["status"] == "COMPLETED"
    assert await balance(container, me.ledger_account_id) == (1_00_000_00 - 12_005_90,) * 2
    rec = await container.reconciliation.run()
    assert rec.report.breaks == 0


@pytest.mark.ac("UC04-AC6")
async def test_external_rejected_by_network_is_reversed(client, container, opener, issuer) -> None:
    me, h, t, net = await _external(client, container, opener, issuer, "987654321001", "REJECTED")
    container.clock.advance(timedelta(seconds=1))  # type: ignore[attr-defined]
    await net.settle_due()
    done = (await client.get(f"/v1/transfers/{t['id']}", headers=h)).json()
    assert done["status"] == "REVERSED" and done["failure_code"].startswith("NETWORK_REJECTED")
    assert await balance(container, me.ledger_account_id) == (1_00_000_00, 1_00_000_00)
    notes = (await client.get("/v1/notifications", headers=h)).json()["items"]
    assert any(n["type"] == "TRANSFER_REVERSED" for n in notes)


@pytest.mark.ac("UC04-AC6")
async def test_external_timeout_is_reversed_within_60s(client, container, opener, issuer) -> None:
    me, h, t, net = await _external(client, container, opener, issuer, "987654321002", "TIMEOUT")
    container.clock.advance(timedelta(seconds=31))  # type: ignore[attr-defined]
    assert await net.settle_due() == 0  # the network never answers
    assert await container.transfers.expire_in_flight() == 1
    done = (await client.get(f"/v1/transfers/{t['id']}", headers=h)).json()
    assert done["status"] == "REVERSED" and done["failure_code"] == "NETWORK_TIMEOUT"
    assert await balance(container, me.ledger_account_id) == (1_00_000_00, 1_00_000_00)


async def test_callback_requires_valid_signature(client) -> None:
    r = await client.post(
        "/v1/internal/network/callbacks",
        json={"originator_ref": "x"},
        headers={"X-Signature": "deadbeef"},
    )
    assert r.status_code == 401


async def test_step_up_questionnaire_yes_holds_then_release(client, container, world, risk) -> None:
    me, friend, h, pid = world
    risk.rule = lambda r: 400  # STEP_UP
    t = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 30_000_00, pid)
        )
    ).json()
    assert t["next_action"] == "QUESTIONNAIRE" and t["risk_band"] == "STEP_UP"
    r = await client.post(
        f"/v1/transfers/{t['id']}/confirm", headers={**h, **idem()}, json={"otp": "123456"}
    )
    assert r.json()["code"] == "TRANSFER_NOT_ACTIONABLE"
    q = await client.post(
        f"/v1/transfers/{t['id']}/questionnaire",
        headers=h,
        json={
            "asked_to_move_money": True,
            "contacted_unexpectedly": False,
            "promised_returns": False,
        },
    )
    assert q.json()["risk_band"] == "HOLD" and q.json()["next_action"] == "OTP"
    r = await client.post(
        f"/v1/transfers/{t['id']}/confirm",
        headers={**h, **idem()},
        json={"otp": await otp_for(container, me.customer_id, "TRANSFER_CONFIRM")},
    )
    assert r.json()["status"] == "HELD"
    assert await balance(container, me.ledger_account_id) == (3_00_000_00, 2_70_000_00)
    async with container.uow() as tx:
        await container.transfers.release_held(tx, uuid.UUID(t["id"]), "ana.analyst")
    done = (await client.get(f"/v1/transfers/{t['id']}", headers=h)).json()
    assert done["status"] == "COMPLETED"
    assert await balance(container, friend.ledger_account_id) == (30_000_00, 30_000_00)


async def test_block_band_blocks(client, world, risk) -> None:
    me, _, h, pid = world
    risk.rule = lambda r: 900
    t = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 1_000_00, pid)
        )
    ).json()
    assert t["status"] == "BLOCKED" and t["next_action"] == "NONE"


async def test_rescore_after_120s(client, container, world, risk) -> None:
    me, _, h, pid = world
    calls: list[RiskRequest] = risk.calls
    t = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 1_000_00, pid)
        )
    ).json()
    container.clock.advance(timedelta(seconds=121))  # type: ignore[attr-defined]
    risk.rule = lambda r: 950
    code = await otp_for(container, me.customer_id, "TRANSFER_CONFIRM")
    r = await client.post(
        f"/v1/transfers/{t['id']}/confirm", headers={**h, **idem()}, json={"otp": code}
    )
    assert r.json()["status"] == "BLOCKED"
    assert len(calls) == 2


async def test_idor_transfers(client, container, world, opener, issuer) -> None:
    me, _, h, pid = world
    t = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 1_000_00, pid)
        )
    ).json()
    other = issuer.headers(sub=str((await opener(0)).customer_id))
    assert (await client.get(f"/v1/transfers/{t['id']}", headers=other)).status_code == 404
    assert (await client.post(f"/v1/transfers/{t['id']}/cancel", headers=other)).status_code == 404
    assert (await client.delete(f"/v1/payees/{pid}", headers=other)).status_code == 404
    r = await client.post(
        "/v1/transfers", headers={**other, **idem()}, json=body(me.account_id, 1_000_00, pid)
    )
    assert r.status_code == 404  # someone else's source account / payee


async def test_cancel_and_sse_initial_state(client, world) -> None:
    me, _, h, pid = world
    t = (
        await client.post(
            "/v1/transfers", headers={**h, **idem()}, json=body(me.account_id, 1_000_00, pid)
        )
    ).json()
    r = await client.post(f"/v1/transfers/{t['id']}/cancel", headers=h)
    assert r.json()["status"] == "CANCELLED"
    async with client.stream("GET", f"/v1/transfers/{t['id']}/events", headers=h) as s:
        first = ""
        async for line in s.aiter_lines():
            if line.startswith("data:"):
                first = line
                break
    assert '"CANCELLED"' in first
