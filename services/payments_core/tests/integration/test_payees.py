"""UC-05 payees: name check, OTP, cooling, NO_MATCH acknowledgement, audit/events, encryption."""

import uuid
from typing import Any

import httpx
import pytest
from payments_core.bootstrap import Container
from payments_core.infrastructure import tables as t
from payments_core.workers.consumers import AuditWriter
from pbip_common.events import EventEnvelope, Streams
from pbip_common.outbox import OutboxRelay
from pbip_common.testing import TokenIssuer
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


async def otp_for(c: Container, customer_id: Any, purpose: str) -> str:
    """Latest OTP from the dev inbox (written after commit, as in ENV=dev)."""
    items = await c.dev_inbox.list(str(customer_id))
    return str(next(i["code"] for i in items if i["purpose"] == purpose))


pytestmark = pytest.mark.integration
AURA = "AURA0000001"


def idem() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


async def add_payee(
    client: httpx.AsyncClient,
    c: Container,
    h: dict[str, str],
    customer_id: Any,
    name: str,
    number: str,
    bank: str = AURA,
    **flags: bool,
) -> dict[str, Any]:
    r = await client.post(
        "/v1/payees",
        headers={**h, **idem()},
        json={"display_name": name, "account_number": number, "bank_code": bank, **flags},
    )
    assert r.status_code == 201, r.text
    pending = r.json()
    code = await otp_for(c, customer_id, "PAYEE_ADD")
    r = await client.post(
        f"/v1/payees/{pending['payee_id']}/confirm", headers={**h, **idem()}, json={"otp": code}
    )
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.ac("UC05-AC4")
async def test_add_internal_payee_match_then_cooling_with_audit_and_event(
    client: httpx.AsyncClient,
    container: Container,
    opener,
    issuer: TokenIssuer,
) -> None:
    me = await opener(10_000_00, name="Asha Verma")
    friend = await opener(0, name="Rahul Mehta")
    h = issuer.headers(sub=str(me.customer_id))
    payee = await add_payee(
        client, container, h, me.customer_id, "Rahul Mehta", friend.account_number
    )
    assert payee["status"] == "COOLING" and payee["name_check_result"] == "MATCH"
    assert payee["is_internal"] is True
    listed = (await client.get("/v1/payees", headers=h)).json()["items"]
    assert [p["id"] for p in listed] == [payee["id"]]

    relay = OutboxRelay(t.outbox, container.sessionmaker, container.redis, container.clock, "pc")
    await relay.run_once()
    added = [
        EventEnvelope.from_stream_fields(f) for _, f in await container.redis.xrange(Streams.PAYEES)
    ]
    assert [e.event_type for e in added] == ["PayeeAdded"]
    assert friend.account_number not in added[0].model_dump_json()
    writer = AuditWriter(container)
    await writer.ensure_group()
    while await writer.poll_once(block_ms=10):
        pass
    rows = await container.audit.search(issuer_principal(), "PAYEE", payee["id"], None, 10, None)
    assert rows[0]["action"] == "PAYEE_ADDED" and rows[0]["after"]["status"] == "COOLING"
    assert rows[0]["actor_id"] == str(me.customer_id)

    assert (await client.delete(f"/v1/payees/{payee['id']}", headers=h)).status_code == 204
    await relay.run_once()
    types = [
        EventEnvelope.from_stream_fields(f).event_type
        for _, f in await container.redis.xrange(Streams.PAYEES)
    ]
    assert types == ["PayeeAdded", "PayeeDeleted"]
    while await writer.poll_once(block_ms=10):
        pass
    actions = [
        r["action"]
        for r in await container.audit.search(
            issuer_principal(), "PAYEE", payee["id"], None, 10, None
        )
    ]
    assert actions == ["PAYEE_DELETED", "PAYEE_ADDED"]


def issuer_principal() -> Any:
    from pbip_common.auth import Principal, Role

    return Principal("auditor", frozenset({Role.COMPLIANCE_OFFICER}))


@pytest.mark.ac("UC05-AC1")
async def test_no_match_requires_second_confirmation(
    client: httpx.AsyncClient,
    container: Container,
    opener,
    issuer: TokenIssuer,
) -> None:
    me = await opener(1_000_00)
    other = await opener(0, name="Kavya Iyer")
    h = issuer.headers(sub=str(me.customer_id))
    body = {
        "display_name": "Aurora Safe Account",
        "account_number": other.account_number,
        "bank_code": AURA,
    }
    check = await client.post("/v1/payees/name-check", headers=h, json=body)
    assert check.json()["result"] == "NO_MATCH" and "fraudsters" in check.json()["warning"].lower()
    r = await client.post("/v1/payees", headers={**h, **idem()}, json=body)
    assert r.status_code == 422 and r.json()["code"] == "NO_MATCH_ACK_REQUIRED"
    payee = await add_payee(
        client,
        container,
        h,
        me.customer_id,
        body["display_name"],
        other.account_number,
        no_match_acknowledged=True,
    )
    assert payee["name_check_result"] == "NO_MATCH"
    assert payee["no_match_acknowledged"] is True


@pytest.mark.ac("UC05-AC2")
async def test_no_payee_without_valid_otp(
    client: httpx.AsyncClient,
    container: Container,
    opener,
    issuer: TokenIssuer,
) -> None:
    me = await opener(1_000_00)
    other = await opener(0, name="Rahul Mehta")
    h = issuer.headers(sub=str(me.customer_id))
    r = await client.post(
        "/v1/payees",
        headers={**h, **idem()},
        json={
            "display_name": "Rahul Mehta",
            "account_number": other.account_number,
            "bank_code": AURA,
        },
    )
    pid = r.json()["payee_id"]
    real = await otp_for(container, me.customer_id, "PAYEE_ADD")
    wrong = "000000" if real != "000000" else "111111"
    # Pending payees are invisible and unusable.
    assert (await client.get("/v1/payees", headers=h)).json()["items"] == []
    t_r = await client.post(
        "/v1/transfers",
        headers={**h, **idem()},
        json={
            "source_account_id": str(me.account_id),
            "payee_id": pid,
            "amount": {"amount_minor": 100_00, "currency": "INR"},
        },
    )
    assert t_r.status_code == 404
    # Another customer cannot confirm it, even with the right code.
    intruder = await opener(0)
    r = await client.post(
        f"/v1/payees/{pid}/confirm",
        headers={**issuer.headers(sub=str(intruder.customer_id)), **idem()},
        json={"otp": real},
    )
    assert r.status_code == 404
    for n in range(3):
        r = await client.post(
            f"/v1/payees/{pid}/confirm", headers={**h, **idem()}, json={"otp": wrong}
        )
        assert r.status_code == 422
        assert r.json()["code"] == ("OTP_ATTEMPTS_EXCEEDED" if n == 2 else "OTP_INVALID")
    # Exhausted: even the right code no longer works and the payee was abandoned.
    r = await client.post(f"/v1/payees/{pid}/confirm", headers={**h, **idem()}, json={"otp": real})
    assert r.status_code == 404
    assert (await client.get("/v1/payees", headers=h)).json()["items"] == []


@pytest.mark.ac("UC05-AC5")
async def test_name_check_limited_to_20_per_hour(
    client: httpx.AsyncClient,
    opener,
    issuer: TokenIssuer,
) -> None:
    me = await opener(0)
    h = issuer.headers(sub=str(me.customer_id))
    body = {"display_name": "Some One", "account_number": "123456789012", "bank_code": AURA}
    codes = [
        (await client.post("/v1/payees/name-check", headers=h, json=body)).status_code
        for _ in range(21)
    ]
    assert codes[:20] == [200] * 20
    assert codes[20] == 429


@pytest.mark.ac("UC05-AC6")
async def test_account_numbers_encrypted_at_rest(
    client: httpx.AsyncClient,
    container: Container,
    opener,
    issuer: TokenIssuer,
    admin_engine: AsyncEngine,
) -> None:
    me = await opener(0)
    other = await opener(0, name="Rahul Mehta")
    await add_payee(
        client,
        container,
        issuer.headers(sub=str(me.customer_id)),
        me.customer_id,
        "Rahul Mehta",
        other.account_number,
    )
    async with admin_engine.connect() as conn:
        dump = " ".join(
            str(v)
            for row in (
                await conn.execute(
                    text("SELECT p.*, a.* FROM payments.payees p, payments.accounts a")
                )
            ).all()
            for v in row
        )
    assert other.account_number not in dump
    assert me.account_number not in dump
    assert "v1." in dump  # envelope ciphertext


async def test_duplicate_and_own_account(
    client: httpx.AsyncClient,
    container: Container,
    opener,
    issuer: TokenIssuer,
) -> None:
    me = await opener(0, name="Asha Verma")
    other = await opener(0, name="Rahul Mehta")
    h = issuer.headers(sub=str(me.customer_id))
    await add_payee(client, container, h, me.customer_id, "Rahul Mehta", other.account_number)
    r = await client.post(
        "/v1/payees",
        headers={**h, **idem()},
        json={
            "display_name": "Rahul Mehta",
            "account_number": other.account_number,
            "bank_code": AURA,
        },
    )
    assert r.status_code == 409 and r.json()["code"] == "PAYEE_DUPLICATE"
    r = await client.post(
        "/v1/payees",
        headers={**h, **idem()},
        json={"display_name": "Asha Verma", "account_number": me.account_number, "bank_code": AURA},
    )
    assert r.json()["code"] == "SAME_ACCOUNT"


async def test_external_payee_via_network_lookup(
    client: httpx.AsyncClient,
    container: Container,
    opener,
    issuer: TokenIssuer,
) -> None:
    me = await opener(0)
    net = container.extras["mock_network"]
    await net.register_account("NOVA0001234", "987654321012", "Meera Iyer")
    h = issuer.headers(sub=str(me.customer_id))
    close = await client.post(
        "/v1/payees/name-check",
        headers=h,
        json={
            "display_name": "Mira Iyer",
            "account_number": "987654321012",
            "bank_code": "NOVA0001234",
        },
    )
    assert close.json()["result"] == "CLOSE_MATCH"
    assert close.json()["matched_name_masked"] == "Meera I***"
    missing = await client.post(
        "/v1/payees",
        headers={**h, **idem()},
        json={"display_name": "X Y", "account_number": "111111111111", "bank_code": "NOVA0001234"},
    )
    assert missing.json()["code"] == "PAYEE_ACCOUNT_NOT_FOUND"
    payee = await add_payee(
        client, container, h, me.customer_id, "Meera Iyer", "987654321012", "NOVA0001234"
    )
    assert payee["is_internal"] is False and payee["status"] == "COOLING"
