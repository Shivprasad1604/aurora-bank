"""Consent and clickstream collection (UC11-AC1, AC2, AC5)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest
from intelligence.bootstrap import Container
from pbip_common.testing import TokenIssuer
from sqlalchemy import text

pytestmark = pytest.mark.integration


async def pick(admin: Any, analytics: bool) -> str:
    row = (
        await admin.execute(
            text("""
            SELECT a.auth_sub FROM intel.customer_attributes a
            WHERE (SELECT granted FROM intel.consents c WHERE c.customer_id = a.customer_id
                   AND c.purpose = 'ANALYTICS' ORDER BY granted_at DESC, id DESC LIMIT 1) = :g
            ORDER BY a.auth_sub LIMIT 1"""),
            {"g": analytics},
        )
    ).first()
    assert row is not None
    return str(row[0])


async def stored(admin: Any, sub: str) -> int:
    return int(
        (
            await admin.execute(
                text("""SELECT count(*) FROM intel.clickstream_events e
                        JOIN intel.customer_attributes a USING (subject_id)
                        WHERE a.auth_sub = :s"""),
                {"s": sub},
            )
        ).scalar_one()
    )


def events(n: int = 3, **extra: Any) -> dict[str, Any]:
    return {
        "events": [
            {"event_name": "page_view", "session_id": "sess-abc", "page": "/app/insights", **extra}
            for _ in range(n)
        ]
    }


async def put(client: httpx.AsyncClient, h: dict[str, str], purpose: str, granted: bool) -> None:
    r = await client.put(
        "/v1/consents",
        json={"purposes": [{"purpose": purpose, "granted": granted}], "notice_version": "2026-10"},
        headers=h,
    )
    assert r.status_code == 200, r.text


@pytest.mark.ac("UC11-AC1")
async def test_no_events_stored_without_consent_and_withdrawal_deletes(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any, container: Container
) -> None:
    sub = await pick(admin, analytics=False)
    h = issuer.headers(sub=sub)
    before = await stored(admin, sub)
    r = await client.post("/v1/collect", json=events(), headers=h)
    assert r.status_code == 202
    assert r.json() == {"accepted": 0, "dropped": 3}
    assert await stored(admin, sub) == before == 0

    await put(client, h, "ANALYTICS", True)
    r = await client.post("/v1/collect", json=events(), headers=h)
    assert r.json()["accepted"] == 3
    assert await stored(admin, sub) == 3

    await put(client, h, "ANALYTICS", False)
    # Raw events are deleted with the withdrawal, and collection stops immediately.
    assert await stored(admin, sub) == 0
    r = await client.post("/v1/collect", json=events(), headers=h)
    assert r.json()["accepted"] == 0
    assert await stored(admin, sub) == 0
    consents = (await client.get("/v1/consents", headers=h)).json()
    analytics = next(p for p in consents["purposes"] if p["purpose"] == "ANALYTICS")
    assert analytics["granted"] is False
    assert len([x for x in consents["history"] if x["purpose"] == "ANALYTICS"]) >= 3


@pytest.mark.ac("UC11-AC1")
async def test_withdrawal_reaches_other_replicas_within_a_minute(
    container: Container, admin: Any
) -> None:
    """Other replicas cache consent for at most CONSENT_TTL_S (< 60 s)."""
    from intelligence.application.service import CONSENT_KEY, CONSENT_TTL_S

    assert CONSENT_TTL_S < 60
    sub = await pick(admin, analytics=True)
    cid = (
        await admin.execute(
            text("SELECT customer_id FROM intel.customer_attributes WHERE auth_sub = :s"),
            {"s": sub},
        )
    ).scalar_one()
    assert await container.intel.has_consent(cid, "ANALYTICS")
    ttl = await container.redis.ttl(CONSENT_KEY.format(cid))
    assert 0 < ttl <= CONSENT_TTL_S


@pytest.mark.ac("UC11-AC1")
async def test_purge_job_removes_events_of_withdrawn_subjects(
    container: Container, admin: Any
) -> None:
    sub = await pick(admin, analytics=False)
    subject = (
        await admin.execute(
            text("SELECT subject_id FROM intel.customer_attributes WHERE auth_sub = :s"),
            {"s": sub},
        )
    ).scalar_one()
    await admin.execute(
        text("""INSERT INTO intel.clickstream_events (event_id, subject_id, session_id,
                event_name, occurred_at, received_at) VALUES (gen_random_uuid(), :s, 'x',
                'page_view', now(), now())"""),
        {"s": subject},
    )
    assert await container.analytics.purge() >= 1
    assert await stored(admin, sub) == 0


@pytest.mark.ac("UC11-AC2")
async def test_pii_in_payload_never_reaches_storage(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    sub = await pick(admin, analytics=True)
    h = issuer.headers(sub=sub)
    body = {
        "events": [
            {
                "event_name": "click",
                "session_id": "s-pii",
                "page": "/app/payees",
                "element_id": "add-payee",
                "name": "Asha Verma",
                "email": "asha@example.com",
                "properties": {
                    "input": "50100012345678",
                    "referrer_page": "9453197648",
                    "variant": "a@b.com",
                    "position": 3,
                },
            },
            {"event_name": "click", "session_id": "s-pii", "element_id": "9453197648"},
            {"event_name": "keypress", "session_id": "s-pii", "properties": {"text": "hunter2"}},
        ]
    }
    r = await client.post("/v1/collect", json=body, headers={**h, "x-client-ip": "198.51.100.23"})
    assert r.status_code == 202
    assert r.json() == {"accepted": 1, "dropped": 2}
    rows = (
        (
            await admin.execute(
                text("SELECT * FROM intel.clickstream_events WHERE session_id = 's-pii'")
            )
        )
        .mappings()
        .all()
    )
    assert len(rows) == 1
    dumped = str(dict(rows[0]))
    for needle in ("Verma", "example.com", "50100012345678", "9453197648", "a@b.com", "hunter2"):
        assert needle not in dumped
    assert rows[0]["properties"] == {"position": 3}
    assert rows[0]["truncated_ip"] == "198.51.100.0"
    assert rows[0]["subject_id"] != sub  # pseudonymous id, not the login subject


async def test_batch_limits(client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any) -> None:
    h = issuer.headers(sub=await pick(admin, analytics=True))
    r = await client.post("/v1/collect", json=events(51), headers=h)
    assert r.status_code in (400, 422)
    big = events(10, properties={"variant": "x" * 60})
    big["events"][0]["page"] = "/app/" + "a" * 40
    r = await client.post("/v1/collect", json={"events": big["events"] * 5}, headers=h)
    assert r.status_code in (202, 400, 422)


async def test_staff_and_unknown_logins_cannot_collect(
    client: httpx.AsyncClient, issuer: TokenIssuer
) -> None:
    r = await client.post(
        "/v1/collect", json=events(), headers=issuer.headers(roles=("DATA_ANALYST",))
    )
    assert r.status_code == 403
    r = await client.post("/v1/collect", json=events(), headers=issuer.headers(sub="nobody"))
    assert r.status_code == 403
    r = await client.post("/v1/collect", json=events())
    assert r.status_code == 401


async def test_burst_of_200_events_is_stored_completely(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    """Concurrency/correctness of a one-second burst. The UC11-AC5 latency target is measured
    inside the compose network (tests/live/test_intel_live.py; ADR 0006 explains why host
    measurements through Docker Desktop's port forwarding are not representative)."""
    sub = await pick(admin, analytics=True)
    h = issuer.headers(sub=sub)
    before = await stored(admin, sub)

    async def one(i: int) -> int:
        await asyncio.sleep(i / 200)
        r = await client.post("/v1/collect", json=events(1), headers=h)
        return int(r.json()["accepted"])

    accepted = await asyncio.gather(*(one(i) for i in range(200)))
    assert sum(accepted) == 200
    assert await stored(admin, sub) == before + 200
