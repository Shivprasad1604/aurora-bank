"""Scoring API: fixtures through the online (Redis) store, persistence, explain, roles,
async scoring of payee adds and logins."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pbip_common.events import EventEnvelope, Streams
from pbip_common.outbox import OutboxRelay
from pbip_common.testing import TokenIssuer
from pbip_features.replay import FIXTURE_ACCOUNT, replay_fixture
from risk_engine.bootstrap import Container
from risk_engine.infrastructure import tables as t
from risk_engine.workers.consumers import on_login, on_payee
from sqlalchemy import text

pytestmark = pytest.mark.integration
FIXTURES = sorted(
    (Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "fraud_scenarios").glob("*.json")
)
H = {"roles": ["SERVICE"]}


def body(cid: str, ctx, subject: str | None = None) -> dict:
    return {
        "subject_type": "TRANSFER",
        "subject_id": subject or str(uuid.uuid4()),
        "customer_id": cid,
        "amount": {"amount_minor": ctx.amount_minor, "currency": "INR"},
        "transfer_type": ctx.transfer_type,
        "source_account_id": FIXTURE_ACCOUNT,
        "payee_id": ctx.payee_id,
        "device_id": ctx.device_id,
        "city": ctx.city,
        "questionnaire_flag": ctx.questionnaire_flag,
        "occurred_at": datetime.fromtimestamp(ctx.at, UTC).isoformat(),
    }


@pytest.mark.ac("UC09-AC1")
@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
async def test_fixtures_via_api(
    client, container: Container, issuer: TokenIssuer, path: Path
) -> None:
    fx = json.loads(path.read_text(encoding="utf-8"))
    cid = str(uuid.uuid4())
    ctx = await replay_fixture(container.store, fx, cid)
    b = body(cid, ctx)
    # Fixtures use non-UUID ids for payees/accounts; map them to UUID-shaped ids via the store.
    pid = str(uuid.uuid5(uuid.NAMESPACE_URL, ctx.payee_id))
    acct = str(uuid.uuid5(uuid.NAMESPACE_URL, FIXTURE_ACCOUNT))
    await _alias(container, cid, ctx.payee_id, pid, acct)
    b["payee_id"], b["source_account_id"] = pid, acct
    r = await client.post("/v1/score", json=b, headers=issuer.headers(**H))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["band"] == fx["expected"]["rules_band"], out
    assert {x["code"] for x in out["reasons"]} & set(fx["expected"]["reason_codes_any"])
    assert out["ruleset_version"] == 2 and out["model_version"] is None


async def _alias(c: Container, cid: str, payee_key: str, pid: str, acct: str) -> None:
    raw = await c.redis.hgetall(f"rf:payee:{payee_key}")
    await c.redis.hset(f"rf:payee:{pid}", mapping=raw)
    bal = await c.redis.hget(f"rf:{cid}:bal", FIXTURE_ACCOUNT)
    await c.redis.hset(f"rf:{cid}:bal", acct, bal)
    out = await c.redis.zrange(f"rf:{cid}:out", 0, -1, withscores=True)
    for member, score in out:
        ref, amount, p = member.decode().split("|")
        if p == payee_key:
            await c.redis.zrem(f"rf:{cid}:out", member)
            await c.redis.zadd(f"rf:{cid}:out", {f"{ref}|{amount}|{pid}": score})


@pytest.mark.ac("UC09-AC4")
async def test_assessment_persisted_and_explained(
    client, container: Container, issuer: TokenIssuer, pg_urls
) -> None:
    fx = json.loads(FIXTURES[0].read_text(encoding="utf-8"))  # S1 account takeover
    cid = str(uuid.uuid4())
    ctx = await replay_fixture(container.store, fx, cid)
    pid = str(uuid.uuid5(uuid.NAMESPACE_URL, ctx.payee_id))
    acct = str(uuid.uuid5(uuid.NAMESPACE_URL, FIXTURE_ACCOUNT))
    await _alias(container, cid, ctx.payee_id, pid, acct)
    b = body(cid, ctx)
    b["payee_id"], b["source_account_id"] = pid, acct
    out = (await client.post("/v1/score", json=b, headers=issuer.headers(**H))).json()
    a = (
        await client.get(
            f"/v1/assessments/{out['assessment_id']}",
            headers=issuer.headers(roles=["FRAUD_ANALYST"]),
        )
    ).json()
    for key in (
        "score",
        "band",
        "reasons",
        "features",
        "ruleset_version",
        "latency_ms",
        "fired_rules",
        "decision_source",
    ):
        assert key in a
    assert "model_version" in a and a["decision_source"] == "ENGINE"
    assert a["features"]["failed_logins_30m"] == 4
    assert {r["rule_key"] for r in a["fired_rules"]} >= {"R002", "R008"}
    ex = (
        await client.get(
            f"/v1/assessments/{out['assessment_id']}/explain",
            headers=issuer.headers(roles=["COMPLIANCE_OFFICER"]),
        )
    ).json()
    assert ex["summary"].startswith("Risk score 1000 out of 1000, so the decision band is BLOCK")
    assert "of your balance within an hour" in ex["summary"]
    relay = OutboxRelay(t.outbox, container.sessionmaker, container.redis, container.clock, "re")
    assert await relay.run_once() == 1
    env = EventEnvelope.from_stream_fields(
        (await container.redis.xrange(Streams.ASSESSMENTS))[0][1]
    )
    assert env.event_type == "RiskAssessed" and env.payload["band"] == "BLOCK"


async def test_roles(client, issuer: TokenIssuer) -> None:
    b = {
        "subject_type": "TRANSFER",
        "subject_id": str(uuid.uuid4()),
        "customer_id": str(uuid.uuid4()),
        "amount": {"amount_minor": 100, "currency": "INR"},
        "transfer_type": "EXTERNAL",
    }
    assert (await client.post("/v1/score", json=b)).status_code == 401
    assert (
        await client.post("/v1/score", json=b, headers=issuer.headers(roles=["CUSTOMER"]))
    ).status_code == 403
    assert (
        await client.get(
            f"/v1/assessments/{uuid.uuid4()}", headers=issuer.headers(roles=["CUSTOMER"])
        )
    ).status_code == 403
    b["amount"]["amount_minor"] = 1.5
    assert (await client.post("/v1/score", json=b, headers=issuer.headers(**H))).status_code == 422


async def test_async_scoring_of_payee_add_and_login(container: Container, pg_urls) -> None:
    cid = str(uuid.uuid4())
    now = datetime(2026, 10, 28, 10, tzinfo=UTC)
    payee = EventEnvelope(
        event_type="PayeeAdded",
        occurred_at=now,
        producer="t",
        payload={
            "payee_id": str(uuid.uuid4()),
            "customer_id": cid,
            "account_number_hmac": "h",
            "bank_code": "NOVA0001234",
            "is_internal": False,
            "name_check_result": "NO_MATCH",
            "device_id": "d1",
            "created_at": now.isoformat(),
        },
    )
    await on_payee(container, payee)
    await on_payee(container, payee)  # redelivery: no second assessment
    login = EventEnvelope(
        event_type="LoginSucceeded",
        occurred_at=now,
        producer="bff",
        payload={
            "keycloak_sub": cid,
            "username": "x",
            "device_id": "d1",
            "city": "Pune",
            "ip_truncated": None,
            "occurred_at": now.isoformat(),
        },
    )
    await on_login(container, login)
    async with container.engine.connect() as conn:
        kinds = [
            r[0]
            for r in await conn.execute(
                text("SELECT subject_type FROM risk.assessments WHERE customer_id = :c ORDER BY 1"),
                {"c": cid},
            )
        ]
    assert kinds == ["LOGIN", "PAYEE_ADD"]
    state = await container.store.load(cid, None, None, now.timestamp() + 1)
    assert "d1" in state.devices and state.last_city == "Pune"


@pytest.mark.ac("UC10-AC5")
async def test_case_outcomes_become_labels_and_reputation(container: Container) -> None:
    from risk_engine.workers.consumers import on_case

    tid = str(uuid.uuid4())
    now = datetime(2026, 10, 28, 12, tzinfo=UTC)
    closed = EventEnvelope(
        event_type="CaseClosed",
        occurred_at=now,
        producer="pc",
        payload={
            "case_id": str(uuid.uuid4()),
            "customer_id": str(uuid.uuid4()),
            "outcome": "SCAM_APP",
            "transfer_ids": [tid],
            "payee_keys": ["hmac1:NOVA0001234"],
            "closed_at": now.isoformat(),
        },
    )
    await on_case(container, closed)
    await on_case(container, closed)  # redelivery is ignored
    async with container.engine.connect() as conn:
        label = (
            await conn.execute(
                text("SELECT label, source FROM risk.fraud_labels WHERE entity_id = :t"), {"t": tid}
            )
        ).one()
    assert tuple(label) == ("SCAM_APP", "ANALYST")
    assert int(await container.redis.get("rf:rep:hmac1:NOVA0001234")) == 1
