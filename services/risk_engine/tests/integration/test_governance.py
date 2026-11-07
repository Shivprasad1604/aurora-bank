"""UC09-AC6 rule governance and UC09-AC7 shadow challenger."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import lightgbm as lgb
import numpy as np
import pytest
from pbip_common.testing import TokenIssuer
from risk_engine.application.scoring import ScoreRequest
from risk_engine.bootstrap import Container
from risk_engine.domain.scoring import band_for, combine, run_rules
from risk_engine.infrastructure.models import FraudModel, columns
from sqlalchemy import text

pytestmark = pytest.mark.integration
ANA, SAM, SARA = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())


def tiny_model(version: str, bias: float) -> FraudModel:
    rng = np.random.default_rng(1)
    x = rng.random((400, len(columns())))
    y = (x[:, 1] + bias * x[:, 0] > 0.9).astype(int)
    booster = lgb.train(
        {"objective": "binary", "verbose": -1, "num_leaves": 4},
        lgb.Dataset(x, y),
        num_boost_round=10,
    )
    return FraudModel(version, booster, [-10.0, 10.0], [0.0, 1.0])


class StubLoader:
    def __init__(self, models: dict[str, FraudModel]) -> None:
        self.models = models

    async def load(self, version: str) -> FraudModel:
        return self.models[version]


def h(issuer: TokenIssuer, sub: str, role: str) -> dict[str, str]:
    return issuer.headers(sub=sub, roles=[role])


@pytest.fixture
async def seeded(container: Container, pg_urls: dict[str, str]) -> Container:
    """Feature snapshots from the last 30 days with labels, for backtests."""
    from sqlalchemy.ext.asyncio import create_async_engine

    eng = create_async_engine(pg_urls["admin"], isolation_level="AUTOCOMMIT")
    async with eng.connect() as conn:
        await conn.execute(text("TRUNCATE risk.approval_requests, risk.backtests CASCADE"))
        await conn.execute(text("TRUNCATE risk.model_deployments, risk.fraud_labels"))
        # Reset governance to the seeded ruleset v1.
        # Back to the migration baseline: ruleset v2 (v1 seed rules + R012, ADR 0008).
        await conn.execute(text("DELETE FROM risk.rulesets WHERE version > 2"))
        await conn.execute(text("UPDATE risk.rulesets SET active = (version = 2)"))
        await conn.execute(text("DELETE FROM risk.rules WHERE maker_id <> 'seed'"))
        await conn.execute(text("UPDATE risk.rules SET status = 'ACTIVE'"))
        now = container.clock.now()
        for i in range(40):
            fraud = i % 4 == 0
            feats = {
                "txn_count_10m": 6 if fraud else 1,
                "amount_minor": 5_000_00,
                "amount_to_p95_90d_ratio": 1.0,
                "payee_reputation_reports": 0,
                "balance_drain_ratio_60m": 0.1,
                "is_first_transfer_to_payee": False,
                "new_device_24h": False,
                "failed_logins_30m": 0,
            }
            sid = str(uuid.uuid4())
            await conn.execute(
                text(
                    "INSERT INTO risk.assessments (id, subject_type, subject_id, customer_id, "
                    "score, "
                    "band, rule_score, reasons, features, latency_ms, ruleset_version, created_at) "
                    "VALUES (gen_random_uuid(), 'TRANSFER', :s, 'c', 0, 'ALLOW', 0, '[]', "
                    "CAST(:f AS jsonb), 1, 1, :t)"
                ),
                {"s": sid, "f": __import__("json").dumps(feats), "t": now - timedelta(days=2)},
            )
            await conn.execute(
                text("INSERT INTO risk.fraud_labels VALUES (:s, :l, 'SYNTHETIC', now())"),
                {"s": sid, "l": "FRAUD_ATO" if fraud else "GENUINE"},
            )
    await eng.dispose()
    container.rules.invalidate()
    return container


@pytest.mark.ac("UC09-AC6")
async def test_rule_lifecycle_with_backtest_maker_checker_and_rollback(
    client: Any,
    seeded: Container,
    issuer: TokenIssuer,
) -> None:
    rule = {
        "rule_key": "R004",
        "name": "Rapid transfers (tighter)",
        "score_weight": 650,
        "condition": {"feature": "txn_count_10m", "op": ">=", "value": 5},
    }
    r = await client.post("/v1/rules", json=rule, headers=h(issuer, ANA, "FRAUD_ANALYST"))
    assert r.status_code == 201
    rid = r.json()["id"]
    assert r.json()["version"] == 2 and r.json()["status"] == "DRAFT"
    bad = await client.post(
        "/v1/rules",
        json={**rule, "condition": {"feature": "x", "op": ">", "value": 1}},
        headers=h(issuer, ANA, "FRAUD_ANALYST"),
    )
    assert bad.status_code == 422
    r = await client.post(f"/v1/rules/{rid}/submit", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    assert r.status_code == 409 and r.json()["code"] == "BACKTEST_REQUIRED"
    bt = (
        await client.post(f"/v1/rules/{rid}/backtest", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    ).json()
    assert bt["alerts_before"] == 0 and bt["alerts_after"] == 10
    assert (bt["added_tp"], bt["added_fp"]) == (10, 0)
    assert (
        await client.post(f"/v1/rules/{rid}/submit", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    ).json()["status"] == "PENDING_APPROVAL"
    approvals = (
        await client.get("/v1/approvals", headers=h(issuer, SAM, "FRAUD_SUPERVISOR"))
    ).json()["items"]
    aid = approvals[0]["id"]
    assert approvals[0]["kind"] == "RULE_ACTIVATE"
    # Analysts cannot approve; the maker cannot approve their own change.
    assert (
        await client.post(f"/v1/approvals/{aid}/approve", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    ).status_code == 403
    same = await client.post(
        f"/v1/approvals/{aid}/approve", headers=h(issuer, ANA, "FRAUD_SUPERVISOR")
    )
    assert same.status_code == 403 and same.json()["code"] == "MAKER_CHECKER"
    ok = await client.post(
        f"/v1/approvals/{aid}/approve", headers=h(issuer, SAM, "FRAUD_SUPERVISOR")
    )
    assert ok.status_code == 200 and ok.json()["status"] == "APPROVED"
    listing = (await client.get("/v1/rules", headers=h(issuer, ANA, "FRAUD_ANALYST"))).json()
    assert listing["active_ruleset_version"] == 3
    statuses = {(r["rule_key"], r["version"]): r["status"] for r in listing["items"]}
    assert statuses[("R004", 2)] == "ACTIVE" and statuses[("R004", 1)] == "RETIRED"
    version, rules = await seeded.rules.active()
    assert version == 3 and next(r for r in rules if r.rule_key == "R004").score_weight == 650

    # Rollback also needs approval and restores the previous version.
    rb = await client.post("/v1/rulesets/rollback", headers=h(issuer, SAM, "FRAUD_SUPERVISOR"))
    assert rb.status_code == 202
    same = await client.post(
        f"/v1/approvals/{rb.json()['id']}/approve", headers=h(issuer, SAM, "FRAUD_SUPERVISOR")
    )
    assert same.json()["code"] == "MAKER_CHECKER"
    await client.post(
        f"/v1/approvals/{rb.json()['id']}/approve", headers=h(issuer, SARA, "FRAUD_SUPERVISOR")
    )
    seeded.rules.invalidate()
    version, rules = await seeded.rules.active()
    assert version == 2 and next(r for r in rules if r.rule_key == "R004").score_weight == 300


async def test_reject_returns_rule_to_draft(
    client: Any, seeded: Container, issuer: TokenIssuer
) -> None:
    rule = {
        "rule_key": "R020",
        "name": "Night and new device",
        "score_weight": 100,
        "condition": {
            "all": [
                {"feature": "is_night", "op": "==", "value": True},
                {"feature": "new_device_24h", "op": "==", "value": True},
            ]
        },
    }
    rid = (
        await client.post("/v1/rules", json=rule, headers=h(issuer, ANA, "FRAUD_ANALYST"))
    ).json()["id"]
    await client.post(f"/v1/rules/{rid}/backtest", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    await client.post(f"/v1/rules/{rid}/submit", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    aid = (await client.get("/v1/approvals", headers=h(issuer, SAM, "FRAUD_SUPERVISOR"))).json()[
        "items"
    ][0]["id"]
    r = await client.post(
        f"/v1/approvals/{aid}/reject",
        json={"reason": "too noisy"},
        headers=h(issuer, SAM, "FRAUD_SUPERVISOR"),
    )
    assert r.json()["status"] == "REJECTED"
    rules = (await client.get("/v1/rules", headers=h(issuer, ANA, "FRAUD_ANALYST"))).json()
    assert next(x for x in rules["items"] if x["id"] == rid)["status"] == "DRAFT"
    assert rules["active_ruleset_version"] == 2


@pytest.mark.ac("UC09-AC7")
async def test_shadow_challenger_scored_but_never_decides(seeded: Container) -> None:
    champion, challenger = tiny_model("champ-v1", 0.0), tiny_model("chall-v2", 3.0)
    seeded.governance._models = StubLoader({"champ-v1": champion, "chall-v2": challenger})
    await seeded.governance.bootstrap_champion("champ-v1")
    await seeded.governance.reload()
    from pbip_common.auth import Principal, Role

    sup = Principal(SAM, frozenset({Role.FRAUD_SUPERVISOR}))
    await seeded.governance.deploy_challenger(sup, "chall-v2")
    assert seeded.models.versions() == ("champ-v1", "chall-v2")
    for i in range(30):
        req = ScoreRequest(
            "TRANSFER",
            str(uuid.uuid4()),
            f"c{i}",
            1_000_00 * (i + 1),
            "EXTERNAL",
            occurred_at=datetime(2026, 10, 27, tzinfo=UTC),
        )
        out = await seeded.scoring.score(req)
        a = await seeded.scoring.get(uuid.UUID(out["assessment_id"]))
        _, rules = await seeded.rules.active()
        r = run_rules(rules, a["features"])
        expected = band_for(combine(r.rule_score, r.floor_band, champion.score(a["features"])[0]))
        assert out["band"] == expected  # decided by champion + rules only
        assert a["shadow_model_version"] == "chall-v2" and a["shadow_score"] is not None
        assert a["model_version"] == "champ-v1"

    class Broken:
        version = "broken"

        def score(self, f: dict) -> tuple[int, list]:
            raise RuntimeError("boom")

    seeded.models.set(champion, Broken())
    out = await seeded.scoring.score(
        ScoreRequest("TRANSFER", str(uuid.uuid4()), "c", 100, "EXTERNAL")
    )
    assert out["band"] in ("ALLOW", "STEP_UP", "HOLD", "BLOCK")  # a broken shadow is ignored


async def test_promotion_requires_shadow_volume_and_approval(
    client: Any, seeded: Container, issuer: TokenIssuer
) -> None:
    champion, challenger = tiny_model("champ-v1", 0.0), tiny_model("chall-v2", 3.0)
    seeded.governance._models = StubLoader({"champ-v1": champion, "chall-v2": challenger})
    await seeded.governance.bootstrap_champion("champ-v1")
    r = await client.post("/v1/models/chall-v2/promote", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    assert r.status_code == 409  # not deployed as challenger yet
    await client.post(
        "/v1/models/chall-v2/deploy-challenger", headers=h(issuer, SAM, "FRAUD_SUPERVISOR")
    )
    r = await client.post("/v1/models/chall-v2/promote", headers=h(issuer, ANA, "FRAUD_ANALYST"))
    assert r.status_code == 409 and "1000 shadow scores" in r.json()["detail"]
    report = (await client.get("/v1/models", headers=h(issuer, ANA, "FRAUD_ANALYST"))).json()
    assert report["loaded"] == {"champion": "champ-v1", "challenger": "chall-v2"}


async def test_labels_lookup_handles_more_ids_than_postgres_parameters(container) -> None:  # type: ignore[no-untyped-def]
    """Backtests look up labels for every snapshot in 30 days; that can exceed 32,767 ids."""
    ids = [f"t-{i}" for i in range(40_000)]
    async with container.gov_store.unit() as tx:
        assert await tx.labels(ids) == {}
