"""Staff analytics (SPEC 14 metric definitions, docs/data/metrics.md) and nightly jobs."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from pbip_common.auth import Principal, Role
from pbip_common.clock import Clock

from intelligence.application.service import DIRTY_KEY, RECO_KEY, IntelService, _jsonable
from intelligence.infrastructure import segmentation
from intelligence.infrastructure.repo import IntelStore

log = structlog.get_logger(__name__)
ANALYST_ROLES = (Role.DATA_ANALYST, Role.COMPLIANCE_OFFICER)


def _num(v: Any) -> Any:
    return float(v) if v is not None and not isinstance(v, int | str | date | datetime) else v


class AnalyticsService:
    def __init__(self, store: IntelStore, svc: IntelService, redis: Any, clock: Clock) -> None:
        self._store = store
        self._svc = svc
        self._redis = redis
        self._clock = clock

    async def overview(self, p: Principal) -> dict[str, Any]:
        p.require(*ANALYST_ROLES)
        now = self._clock.now()
        async with self._store.unit() as tx:
            dau = await tx.active_users(now - timedelta(days=1), now)
            wau = await tx.active_users(now - timedelta(days=7), now)
            mau = await tx.active_users(now - timedelta(days=30), now)
            stats = await tx.session_stats(now - timedelta(days=30))
            funnel = await tx.view("v_transfer_funnel", "initiated")
            adoption = await tx.feature_adoption(now - timedelta(days=30))
        users = int(stats["users"]) or 1
        return {
            "dau": dau,
            "wau": wau,
            "mau": mau,
            "sessions_per_user_30d": round(int(stats["sessions"]) / users, 2),
            "avg_session_seconds_30d": round(float(stats["avg_secs"]), 1),
            "transfer_funnel": _jsonable(funnel[0]) if funnel else None,
            "feature_adoption": adoption,
            "as_of": now.isoformat(),
        }

    async def engagement(self, p: Principal) -> list[dict[str, Any]]:
        p.require(*ANALYST_ROLES)
        async with self._store.unit() as tx:
            return [_jsonable(r) for r in await tx.view("v_daily_engagement", "day DESC", 120)]

    async def spend(self, p: Principal) -> dict[str, Any]:
        p.require(*ANALYST_ROLES)
        async with self._store.unit() as tx:
            rows = await tx.view(
                "v_spend_by_segment_category_month", "month DESC, segment_code, category", 2000
            )
            ivs = await tx.income_vs_spend()
        return {
            "spend_by_segment_category_month": [_jsonable(r) for r in rows],
            "income_vs_spend": [_jsonable(r) for r in ivs],
        }

    async def segments(self, p: Principal) -> list[dict[str, Any]]:
        p.require(*ANALYST_ROLES)
        async with self._store.unit() as tx:
            return [_jsonable(r) for r in await tx.segments()]

    async def product_affinity(self, p: Principal) -> list[dict[str, Any]]:
        p.require(*ANALYST_ROLES)
        async with self._store.unit() as tx:
            rows = await tx.view("v_product_affinity", "segment_code, lift DESC NULLS LAST", 500)
        return [{k: _num(v) for k, v in r.items()} for r in rows]

    async def reco_performance(self, p: Principal) -> dict[str, Any]:
        p.require(*ANALYST_ROLES)
        async with self._store.unit() as tx:
            daily = await tx.view("v_reco_performance_daily", "day DESC", 90)
            by_product = await tx.reco_performance()
        out = []
        for r in by_product:
            imp = int(r["impressions"]) or 0
            out.append(
                {
                    **r,
                    "ctr": round(int(r["clicks"]) / imp, 4) if imp else None,
                    "conversion": round(int(r["applications"]) / imp, 4) if imp else None,
                }
            )
        return {"daily": [_jsonable(r) for r in daily], "by_product": out}

    # jobs ----------------------------------------------------------------
    async def nightly(self) -> dict[str, Any]:
        """Profiles for everyone, segmentation, then recommendations for consenting customers."""
        async with self._store.unit() as tx:
            ids = [
                r["customer_id"]
                for r in await tx.q(
                    "SELECT customer_id FROM intel.customer_attributes ORDER BY customer_id"
                )
            ]
        for i in range(0, len(ids), 200):
            async with self._store.unit() as tx:
                for cid in ids[i : i + 200]:
                    await self._svc.compute_profile(cid, tx)
        seg = await self.segment()
        self._svc.reset_affinity()
        n = await self.recommend_all()
        return {"profiles": len(ids), "segments": seg, "recommendations_for": n}

    async def segment(self) -> dict[str, Any]:
        async with self._store.unit() as tx:
            profiles = await tx.all_profiles()
            if len(profiles) < 30:
                return {"skipped": "not enough profiles"}
            res = segmentation.fit([segmentation.features(p) for p in profiles])
            now = self._clock.now()
            await tx.replace_segments(
                [{**s, "computed_at": now} for s in res.segments],
                {p["customer_id"]: code for p, code in zip(profiles, res.labels, strict=True)},
            )
        log.info("segmentation_done", k=res.k, silhouette=res.silhouette)
        return {"k": res.k, "silhouette": res.silhouette}

    async def recommend_all(self) -> int:
        async with self._store.unit() as tx:
            ids = await tx.consenting("PERSONALISATION")
            products = await tx.products()
        for i in range(0, len(ids), 200):
            async with self._store.unit() as tx:
                for cid in ids[i : i + 200]:
                    await self._svc.refresh(cid, products, tx)
            await self._redis.delete(*[RECO_KEY.format(c) for c in ids[i : i + 200]])
        return len(ids)

    async def refresh_dirty(self) -> int:
        """Event-driven refresh: salary credits, large movements, risk profile, fraud cases."""
        n = 0
        while (raw := await self._redis.spop(DIRTY_KEY)) is not None:
            cid = UUID(raw.decode() if isinstance(raw, bytes) else raw)
            await self._svc.compute_profile(cid)
            if await self._svc.has_consent(cid, "PERSONALISATION"):
                await self._svc.refresh(cid)
            n += 1
        return n

    async def purge(self) -> int:
        async with self._store.unit() as tx:
            return await tx.purge_withdrawn_clickstream()
