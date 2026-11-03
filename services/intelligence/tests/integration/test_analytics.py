"""Segmentation (UC11-AC3) and dashboard numbers vs SQL reference queries (UC11-AC4)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from intelligence.bootstrap import Container
from intelligence.domain.segments import DESCRIPTIONS
from intelligence.infrastructure import segmentation
from pbip_common.testing import TokenIssuer
from sqlalchemy import text

pytestmark = pytest.mark.integration


def analyst(issuer: TokenIssuer) -> dict[str, str]:
    return issuer.headers(roles=("DATA_ANALYST",))


@pytest.mark.ac("UC11-AC3")
async def test_segmentation_quality_names_and_determinism(
    container: Container, nightly_done: dict[str, Any]
) -> None:
    seg = nightly_done["segments"]
    assert 4 <= seg["k"] <= 6
    assert seg["silhouette"] >= 0.25
    async with container.store.unit() as tx:
        profiles = await tx.all_profiles()
        rows = await tx.segments()
    assert len(rows) == seg["k"]
    assert len({r["code"] for r in rows}) == len(rows)
    for r in rows:
        assert r["code"] in DESCRIPTIONS
        assert r["name"] and len(r["description"]) > 20
    feats = [segmentation.features(p) for p in profiles]
    a, b = segmentation.fit(feats), segmentation.fit(feats)
    assert a.labels == b.labels
    assert a.silhouette == b.silhouette
    assert sum(r["size"] for r in rows) == len(profiles)


@pytest.mark.ac("UC11-AC4")
async def test_dashboard_numbers_equal_reference_queries(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    h = analyst(issuer)
    spend = (await client.get("/v1/analytics/spend", headers=h)).json()
    ref = {
        (r[0], r[1], str(r[2])): int(r[3])
        for r in (
            await admin.execute(
                text("""
                SELECT coalesce(p.segment_code, 'UNSEGMENTED'), f.category,
                       date_trunc('month', f.occurred_at AT TIME ZONE 'Asia/Kolkata')::date,
                       sum(f.amount_minor)
                FROM intel.txn_facts f
                LEFT JOIN intel.behaviour_profiles p ON p.customer_id = f.customer_id
                WHERE f.direction = 'DR' AND f.category NOT IN ('Transfers', 'Investments')
                GROUP BY 1, 2, 3""")
            )
        ).all()
    }
    got = {
        (r["segment_code"], r["category"], r["month"]): int(r["spend_minor"])
        for r in spend["spend_by_segment_category_month"]
    }
    assert got == ref

    funnel_ref = (
        await admin.execute(
            text("""SELECT count(*), count(*) FILTER (WHERE final_status = 'COMPLETED')
                    FROM intel.transfer_facts""")
        )
    ).one()
    overview = (await client.get("/v1/analytics/overview", headers=h)).json()
    assert overview["transfer_funnel"]["initiated"] == funnel_ref[0]
    assert overview["transfer_funnel"]["completed"] == funnel_ref[1]

    eng = (await client.get("/v1/analytics/engagement", headers=h)).json()
    day_ref = {
        str(r[0]): (int(r[1]), int(r[2]))
        for r in (
            await admin.execute(
                text("""SELECT (occurred_at AT TIME ZONE 'Asia/Kolkata')::date,
                               count(DISTINCT subject_id), count(DISTINCT session_id)
                        FROM intel.clickstream_events GROUP BY 1""")
            )
        ).all()
    }
    for row in eng:
        assert (row["active_users"], row["sessions"]) == day_ref[row["day"]]

    aff = (await client.get("/v1/analytics/product-affinity", headers=h)).json()
    held = (
        await admin.execute(
            text("""SELECT p.segment_code, cp.product_id, count(*)::float / (
                      SELECT count(*) FROM intel.behaviour_profiles p2
                      WHERE p2.segment_code = p.segment_code)
                    FROM intel.customer_products cp JOIN intel.behaviour_profiles p
                    USING (customer_id) GROUP BY 1, 2""")
        )
    ).all()
    ref_rate = {(r[0], r[1]): round(float(r[2]), 6) for r in held}
    assert {(r["segment_code"], r["product_id"]): round(r["adoption_rate"], 6) for r in aff} == (
        ref_rate
    )
    segs = (await client.get("/v1/analytics/segments", headers=h)).json()
    seg_ref = dict(
        (
            await admin.execute(
                text("SELECT segment_code, count(*) FROM intel.behaviour_profiles GROUP BY 1")
            )
        ).all()
    )
    assert {s["code"]: s["size"] for s in segs} == seg_ref


async def test_reco_performance_counts(
    client: httpx.AsyncClient, issuer: TokenIssuer, admin: Any
) -> None:
    perf = (await client.get("/v1/analytics/recommendations", headers=analyst(issuer))).json()
    total = (
        await admin.execute(
            text("SELECT count(*) FROM intel.recommendation_feedback WHERE type = 'IMPRESSION'")
        )
    ).scalar_one()
    assert sum(r["impressions"] for r in perf["by_product"]) == total


async def test_analytics_is_staff_only(client: httpx.AsyncClient, issuer: TokenIssuer) -> None:
    for name in ("overview", "spend", "segments"):
        r = await client.get(f"/v1/analytics/{name}", headers=issuer.headers(sub="x"))
        assert r.status_code == 403
        r = await client.get(
            f"/v1/analytics/{name}", headers=issuer.headers(roles=("FRAUD_ANALYST",))
        )
        assert r.status_code == 403
    r = await client.get("/v1/analytics/nope", headers=analyst(issuer))
    assert r.status_code == 404
