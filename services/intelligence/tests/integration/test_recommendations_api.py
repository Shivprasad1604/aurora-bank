"""Recommendations, loans and risk profiles through the API (UC12-AC1, AC2, AC5, AC6)."""

from __future__ import annotations

import statistics
import time
from typing import Any
from uuid import UUID

import httpx
import pytest
from intelligence.bootstrap import Container
from intelligence.domain.recommend import eligible, inr, suitable
from pbip_common.testing import TokenIssuer
from sqlalchemy import text

pytestmark = pytest.mark.integration


async def sub_with(admin: Any, purpose: str, granted: bool, extra: str = "") -> str:
    row = (
        await admin.execute(
            text(f"""
            SELECT a.auth_sub FROM intel.customer_attributes a
            JOIN intel.behaviour_profiles p USING (customer_id)
            WHERE (SELECT granted FROM intel.consents c WHERE c.customer_id = a.customer_id
                   AND c.purpose = :p ORDER BY granted_at DESC, id DESC LIMIT 1) = :g {extra}
            ORDER BY a.auth_sub LIMIT 1"""),
            {"p": purpose, "g": granted},
        )
    ).first()
    assert row is not None, f"no customer with {purpose}={granted} {extra}"
    return str(row[0])


@pytest.mark.ac("UC12-AC1")
async def test_no_stored_recommendation_violates_eligibility_or_suitability(
    container: Container, nightly_done: dict[str, Any]
) -> None:
    """Over every consenting synthetic customer in the seeded dataset."""
    assert nightly_done["recommendations_for"] > 50
    async with container.store.unit() as tx:
        products = {p["id"]: p for p in await tx.products()}
        rows = await tx.q("SELECT * FROM intel.recommendations ORDER BY customer_id, rank")
        by_customer: dict[UUID, list[dict[str, Any]]] = {}
        for r in rows:
            by_customer.setdefault(r["customer_id"], []).append(r)
        assert len(by_customer) > 50
        for cid, recs in by_customer.items():
            cust = await container.intel._customer(tx, cid)
            assert cust is not None
            assert len(recs) <= 5
            assert sum(products[r["product_id"]]["family"] == "LOAN" for r in recs) <= 1
            for r in recs:
                p = products[r["product_id"]]
                assert eligible(p, cust), (cid, r["product_id"])
                assert suitable(p, cust), (cid, r["product_id"])
                assert r["product_id"] not in cust.held


@pytest.mark.ac("UC12-AC2")
async def test_reasons_quote_the_customers_real_values(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any, container: Container
) -> None:
    async with container.store.unit() as tx:
        profiles = {
            r["customer_id"]: r for r in await tx.q("SELECT * FROM intel.behaviour_profiles")
        }
        recs = await tx.q("SELECT * FROM intel.recommendations")
    assert recs
    for r in recs:
        prof = profiles[r["customer_id"]]
        reasons = " ".join(r["reasons"])
        assert any(ch.isdigit() for ch in reasons) or "₹" in reasons
        if "income of about" in reasons:
            assert inr(int(prof["monthly_income_minor"])) in reasons
        if "has sat idle" in reasons:
            assert inr(int(prof["idle_balance_minor"])) in reasons
    sub = await sub_with(admin, "PERSONALISATION", True)
    body = (await client.get("/v1/recommendations", headers=issuer.headers(sub=sub))).json()
    assert body["personalised"] is True
    assert all(1 <= len(i["reasons"]) <= 3 for i in body["items"])


@pytest.mark.ac("UC12-AC5")
async def test_without_personalisation_only_labelled_generic_products(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    sub = await sub_with(admin, "PERSONALISATION", False)
    r = await client.get("/v1/recommendations", headers=issuer.headers(sub=sub))
    assert r.status_code == 200
    body = r.json()
    assert body["personalised"] is False
    assert body["items"]
    for item in body["items"]:
        assert item["personalised"] is False
        assert item["label"] == "Not personalised"
        assert item["id"] is None
        assert "not based on your data" in item["reasons"][0]
    cid = (
        await admin.execute(
            text("SELECT customer_id FROM intel.customer_attributes WHERE auth_sub = :s"),
            {"s": sub},
        )
    ).scalar_one()
    stored = (
        await admin.execute(
            text("SELECT count(*) FROM intel.recommendations WHERE customer_id = :c"), {"c": cid}
        )
    ).scalar_one()
    assert stored == 0


async def test_withdrawing_personalisation_removes_personalised_recos(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    sub = await sub_with(admin, "PERSONALISATION", True, "AND a.age < 40")
    h = issuer.headers(sub=sub)
    assert (await client.get("/v1/recommendations", headers=h)).json()["personalised"]
    r = await client.put(
        "/v1/consents",
        json={
            "purposes": [{"purpose": "PERSONALISATION", "granted": False}],
            "notice_version": "2026-10",
        },
        headers=h,
    )
    assert r.status_code == 200
    assert (await client.get("/v1/recommendations", headers=h)).json()["personalised"] is False
    await client.put(
        "/v1/consents",
        json={
            "purposes": [{"purpose": "PERSONALISATION", "granted": True}],
            "notice_version": "2026-10",
        },
        headers=h,
    )


async def test_stale_notice_version_is_rejected(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    sub = await sub_with(admin, "PERSONALISATION", True)
    r = await client.put(
        "/v1/consents",
        json={"purposes": [{"purpose": "ANALYTICS", "granted": True}], "notice_version": "2020"},
        headers=issuer.headers(sub=sub),
    )
    assert r.status_code == 422


async def test_dismissal_feedback_and_cooldown(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    sub = await sub_with(admin, "PERSONALISATION", True, "AND a.age BETWEEN 25 AND 45")
    h = issuer.headers(sub=sub)
    items = (await client.get("/v1/recommendations", headers=h)).json()["items"]
    assert items
    first = items[0]
    r = await client.post(
        f"/v1/recommendations/{first['id']}/feedback", json={"type": "IMPRESSION"}, headers=h
    )
    assert r.status_code == 204
    r = await client.post(
        f"/v1/recommendations/{first['id']}/feedback",
        json={"type": "DISMISS", "reason": "not now"},
        headers=h,
    )
    assert r.status_code == 204
    after = (await client.get("/v1/recommendations", headers=h)).json()["items"]
    assert first["product_id"] not in {i["product_id"] for i in after}


async def test_feedback_on_someone_elses_recommendation_is_404(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    owner = await sub_with(admin, "PERSONALISATION", True)
    items = (await client.get("/v1/recommendations", headers=issuer.headers(sub=owner))).json()[
        "items"
    ]
    other = (
        await admin.execute(
            text("SELECT auth_sub FROM intel.customer_attributes WHERE auth_sub <> :s LIMIT 1"),
            {"s": owner},
        )
    ).scalar_one()
    r = await client.post(
        f"/v1/recommendations/{items[0]['id']}/feedback",
        json={"type": "CLICK"},
        headers=issuer.headers(sub=other),
    )
    assert r.status_code == 404


@pytest.mark.ac("UC12-AC6")
async def test_get_recommendations_p95_under_300ms(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    h = issuer.headers(sub=await sub_with(admin, "PERSONALISATION", True))
    await client.get("/v1/recommendations", headers=h)  # precomputed nightly; first call caches
    lat = []
    for _ in range(100):
        t0 = time.perf_counter()
        r = await client.get("/v1/recommendations", headers=h)
        lat.append(time.perf_counter() - t0)
        assert r.status_code == 200
    p95 = statistics.quantiles(lat, n=20)[-1]
    assert p95 < 0.300, f"p95={p95 * 1000:.0f} ms"


@pytest.mark.ac("UC12-AC4")
async def test_emi_endpoint_matches_reference(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    h = issuer.headers(sub=await sub_with(admin, "PERSONALISATION", True))
    r = await client.post(
        "/v1/loans/emi",
        json={
            "principal": {"amount_minor": 1_00_000_00, "currency": "INR"},
            "annual_rate_bps": 1200,
            "tenure_months": 12,
        },
        headers=h,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["emi"] == {"amount_minor": 8_884_88, "currency": "INR"}
    assert len(body["schedule"]) == 12
    assert sum(i["principal_minor"] for i in body["schedule"]) == 1_00_000_00
    r = await client.post(
        "/v1/loans/emi",
        json={
            "principal": {"amount_minor": 1000.5, "currency": "INR"},
            "annual_rate_bps": 1200,
            "tenure_months": 12,
        },
        headers=h,
    )
    assert r.status_code == 422  # no float money


async def test_eligibility_and_application(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    sub = await sub_with(
        admin,
        "PERSONALISATION",
        True,
        "AND a.age BETWEEN 25 AND 55 AND p.monthly_income_minor > 6000000 "
        "AND p.income_regularity > 0.8",
    )
    h = issuer.headers(sub=sub)
    q = {
        "product_id": "LN-PERSONAL",
        "amount": {"amount_minor": 1_00_000_00, "currency": "INR"},
        "tenure_months": 36,
    }
    el = (await client.post("/v1/loans/eligibility", json=q, headers=h)).json()
    assert "eligible" in el and el["foir_limit_bps"] in (5000, 5500)
    assert el["max_eligible"]["amount_minor"] >= 0
    r = await client.post("/v1/loans/applications", json=q, headers=h)
    if el["eligible"]:
        assert r.status_code == 201, r.text
        assert r.json()["status"] == "SUBMITTED"
        apps = (await client.get("/v1/loans/applications", headers=h)).json()["items"]
        assert any(a["id"] == r.json()["id"] for a in apps)
    else:
        assert r.status_code == 422
    too_big = {**q, "amount": {"amount_minor": 10**13, "currency": "INR"}}
    assert (await client.post("/v1/loans/eligibility", json=too_big, headers=h)).status_code == 422
    not_loan = {**q, "product_id": "FD-1Y"}
    assert (await client.post("/v1/loans/eligibility", json=not_loan, headers=h)).status_code == 422


async def test_risk_profile_flow_and_allocation(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    h = issuer.headers(sub=await sub_with(admin, "PERSONALISATION", True))
    qs = (await client.get("/v1/risk-profile/questionnaire", headers=h)).json()
    assert len(qs["questions"]) == 8
    answers = {q["id"]: 0 for q in qs["questions"]}
    r = await client.post("/v1/risk-profile", json={"answers": answers}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["profile"]["category"] == "CONSERVATIVE"
    assert body["profile"]["score"] == 8
    assert "not investment advice" in body["disclaimer"]
    equity = next(a for a in body["allocation"] if a["asset_class"] == "Equity")
    assert equity["max_pct"] <= 10
    # Suitability follows immediately: a conservative profile gets only level-1 products.
    recos = (await client.get("/v1/recommendations", headers=h)).json()["items"]
    prods = {p["id"]: p for p in (await client.get("/v1/products", headers=h)).json()["items"]}
    assert all(prods[i["product_id"]]["risk_level"] == 1 for i in recos)
    bad = await client.post("/v1/risk-profile", json={"answers": {"q1": 9}}, headers=h)
    assert bad.status_code == 422


async def test_insights_and_privacy_export(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    h = issuer.headers(sub=await sub_with(admin, "PERSONALISATION", True))
    s = (await client.get("/v1/insights/summary", headers=h)).json()
    assert 0 <= s["health_score"] <= 100
    assert set(s["health_factors"]) == {
        "savings_rate",
        "spend_stability",
        "emergency_buffer_months",
    }
    sp = (await client.get("/v1/insights/spending", headers=h)).json()
    assert sp["by_category_month"] and sp["income_vs_spend"]
    assert all(isinstance(x["amount"]["amount_minor"], int) for x in sp["by_category_month"])
    ex = (await client.post("/v1/privacy/export", headers=h)).json()
    assert {"consents", "profile", "recommendations", "loan_applications"} <= set(ex)
    assert "attributes" not in ex


async def test_staff_cannot_use_customer_endpoints(
    client: httpx.AsyncClient, issuer: TokenIssuer
) -> None:
    h = issuer.headers(roles=("FRAUD_ANALYST",))
    for path in ("/v1/recommendations", "/v1/insights/summary", "/v1/consents"):
        assert (await client.get(path, headers=h)).status_code == 403
