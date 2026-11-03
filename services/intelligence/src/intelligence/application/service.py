"""Intelligence use cases: consent, collection, profiles, products, loans, risk profiles,
recommendations, insights and privacy export.

Every customer-facing call resolves the customer from the session principal; nothing takes a
customer id from the request (SPEC 5.3).
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import structlog
from pbip_common.auth import Principal, Role
from pbip_common.categories import default_categoriser
from pbip_common.clock import Clock
from pbip_common.crypto import hmac_hex
from pbip_common.errors import Forbidden, NotFound, ValidationFailed
from pbip_common.events import Streams
from pbip_common.ids import uuid7
from prometheus_client import Counter, Histogram

from intelligence.domain import collect as col
from intelligence.domain import investing, loans
from intelligence.domain.profile import MonthAgg, build_profile
from intelligence.domain.recommend import (
    Customer,
    Rec,
    non_personalised,
    recommend,
    segment_affinity,
)
from intelligence.infrastructure.repo import IntelStore, IntelTx

log = structlog.get_logger(__name__)

PURPOSES = ("ANALYTICS", "PERSONALISATION", "ASSISTANT_HISTORY")
CONSENT_TTL_S = 30  # withdrawal reaches every replica within 30 s (UC11-AC1: < 1 min)
RECO_KEY = "intel:reco:{}"
CONSENT_KEY = "intel:consent:{}"
DIRTY_KEY = "intel:dirty"
FEEDBACK_TYPES = ("IMPRESSION", "CLICK", "DISMISS", "APPLY")

COLLECTED = Counter("intel_collect_events_total", "Clickstream events", ["outcome"])
RECO_SERVED = Counter("intel_recommendations_served_total", "Recommendation responses", ["source"])
RECO_LATENCY = Histogram("intel_recommendations_compute_seconds", "Recommendation compute time")


@dataclass(frozen=True, slots=True)
class Ident:
    customer_id: UUID
    subject_id: str


def _jsonable(v: Any) -> Any:
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat()
    if isinstance(v, UUID):
        return str(v)
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_jsonable(x) for x in v]
    return v


def _month_aggs(rows: list[dict[str, Any]], by_cat: list[dict[str, Any]]) -> list[MonthAgg]:
    cats: dict[Any, dict[str, int]] = {}
    for r in by_cat:
        cats.setdefault(r["month"], {})[r["category"]] = int(r["amount_minor"])
    out = []
    for r in rows:
        month = r["m"].date() if isinstance(r["m"], datetime) else r["m"]
        out.append(
            MonthAgg(
                int(r["income"]),
                int(r["salary_like"]),
                int(r["spend"]),
                int(r["emi"]),
                cats.get(month, {}),
                int(r["end_balance"]) if r["end_balance"] is not None else None,
            )
        )
    return out


class IntelService:
    def __init__(
        self,
        store: IntelStore,
        redis: Any,
        clock: Clock,
        hmac_key: bytes,
        notice_version: str,
        reco_ttl_days: int = 7,
    ) -> None:
        self._store = store
        self._redis = redis
        self._clock = clock
        self._hmac = hmac_key
        self._notice = notice_version
        self._ttl = timedelta(days=reco_ttl_days)
        self._idents: dict[str, Ident] = {}
        self._affinity: dict[str, dict[str, float]] | None = None

    # identity --------------------------------------------------------------
    def subject_for(self, customer_id: UUID | str) -> str:
        """Pseudonymous analytics id: HMAC(customer id). Not reversible without the key."""
        return hmac_hex(self._hmac, f"subject:{customer_id}")

    async def resolve(self, p: Principal) -> Ident:
        p.require(Role.CUSTOMER)
        if (hit := self._idents.get(p.subject)) is not None:
            return hit
        async with self._store.unit() as tx:
            row = await tx.customer_by_sub(p.subject)
        if row is None:
            raise Forbidden("no customer profile for this login")
        ident = Ident(row["customer_id"], row["subject_id"])
        self._idents[p.subject] = ident
        return ident

    # consent ---------------------------------------------------------------
    @staticmethod
    def _current(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        cur: dict[str, dict[str, Any]] = {}
        for r in rows:  # newest first
            cur.setdefault(r["purpose"], r)
        return cur

    async def consents(self, p: Principal) -> dict[str, Any]:
        me = await self.resolve(p)
        async with self._store.unit() as tx:
            rows = await tx.consent_rows(me.customer_id)
        return self._consent_view(rows)

    def _consent_view(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        cur = self._current(rows)
        return {
            "notice_version": self._notice,
            "purposes": [
                {
                    "purpose": pu,
                    "granted": bool(cur[pu]["granted"]) if pu in cur else False,
                    "updated_at": _jsonable(cur[pu]["granted_at"]) if pu in cur else None,
                }
                for pu in PURPOSES
            ],
            "history": [
                _jsonable(
                    {
                        k: r[k]
                        for k in (
                            "purpose",
                            "granted",
                            "notice_version",
                            "granted_at",
                            "withdrawn_at",
                        )
                    }
                )
                for r in rows[:50]
            ],
        }

    async def put_consents(
        self, p: Principal, changes: list[tuple[str, bool]], notice_version: str
    ) -> dict[str, Any]:
        me = await self.resolve(p)
        if notice_version != self._notice:
            raise ValidationFailed(
                "please review the current privacy notice", current_notice_version=self._notice
            )
        now = self._clock.now()
        async with self._store.unit() as tx:
            cur = self._current(await tx.consent_rows(me.customer_id))
            for purpose, granted in changes:
                if purpose not in PURPOSES:
                    raise ValidationFailed(f"unknown purpose {purpose}")
                if purpose in cur and bool(cur[purpose]["granted"]) == granted:
                    continue
                await tx.insert_consent(me.customer_id, purpose, granted, notice_version, now)
                await tx.emit(
                    Streams.CONSENTS,
                    "ConsentChanged",
                    {
                        "customer_id": str(me.customer_id),
                        "purpose": purpose,
                        "granted": granted,
                        "notice_version": notice_version,
                        "occurred_at": now.isoformat(),
                    },
                    customer_id=str(me.customer_id),
                )
                await tx.audit(
                    "CONSENT_CHANGED",
                    "consent",
                    f"{me.customer_id}:{purpose}",
                    p.subject,
                    now,
                    {"purpose": purpose, "granted": granted},
                )
                if purpose == "ANALYTICS" and not granted:
                    # Raw events are deleted now; the hourly purge job is the backstop.
                    await tx.x(
                        "DELETE FROM intel.clickstream_events WHERE subject_id = :s",
                        s=me.subject_id,
                    )
                if purpose == "PERSONALISATION" and not granted:
                    await tx.x(
                        "DELETE FROM intel.recommendations WHERE customer_id = :c", c=me.customer_id
                    )
            rows = await tx.consent_rows(me.customer_id)
        await self._redis.delete(
            CONSENT_KEY.format(me.customer_id), RECO_KEY.format(me.customer_id)
        )
        return self._consent_view(rows)

    async def has_consent(self, customer_id: UUID, purpose: str) -> bool:
        key = CONSENT_KEY.format(customer_id)
        cached = await self._redis.hget(key, purpose)
        if cached is not None:
            return bool(cached in (b"1", "1"))
        async with self._store.unit() as tx:
            cur = self._current(await tx.consent_rows(customer_id))
        values = {pu: "1" if pu in cur and cur[pu]["granted"] else "0" for pu in PURPOSES}
        await self._redis.hset(key, mapping=values)
        await self._redis.expire(key, CONSENT_TTL_S)
        return values[purpose] == "1"

    # collection ------------------------------------------------------------
    async def collect(
        self, p: Principal, events: list[dict[str, Any]], raw_size: int, ip: str | None
    ) -> dict[str, int]:
        me = await self.resolve(p)
        if len(events) > col.MAX_EVENTS or raw_size > col.MAX_BYTES:
            raise ValidationFailed(
                "batch too large", max_events=col.MAX_EVENTS, max_bytes=col.MAX_BYTES
            )
        if not await self.has_consent(me.customer_id, "ANALYTICS"):
            COLLECTED.labels("no_consent").inc(len(events))
            return {"accepted": 0, "dropped": len(events)}
        now = self._clock.now()
        tip = col.truncate_ip(ip)
        rows: list[dict[str, Any]] = []
        for e in events:
            clean = col.clean_event(e)
            if clean is None:
                continue
            occurred = e.get("occurred_at")
            at = occurred if isinstance(occurred, datetime) else now
            if at > now + timedelta(minutes=5) or at < now - timedelta(days=1):
                at = now  # clamp client clocks
            rows.append(
                {
                    "event_id": uuid7(),
                    "subject_id": me.subject_id,
                    "element_id": None,
                    "product_id": None,
                    "recommendation_id": None,
                    **clean,
                    "truncated_ip": tip,
                    "occurred_at": at,
                    "received_at": now,
                }
            )
        async with self._store.unit() as tx:
            await tx.insert_clicks(rows)
        COLLECTED.labels("accepted").inc(len(rows))
        COLLECTED.labels("dropped").inc(len(events) - len(rows))
        return {"accepted": len(rows), "dropped": len(events) - len(rows)}

    # transactional facts (consumers) --------------------------------------
    async def on_transaction(self, event_id: UUID, p: dict[str, Any]) -> None:
        cid = UUID(p["customer_id"])
        category = default_categoriser().categorise(p.get("merchant_code"), p.get("channel"))
        now = self._clock.now()
        async with self._store.unit() as tx:
            if not await tx.mark_processed(event_id, "intel-txn-facts", now):
                return
            await tx.insert_txn(
                {
                    "txn_id": UUID(p["txn_id"]),
                    "customer_id": cid,
                    "subject_id": self.subject_for(cid),
                    "account_id": UUID(p["account_id"]),
                    "direction": p["direction"],
                    "amount_minor": int(p["amount"]["amount_minor"]),
                    "balance_after_minor": int(p["balance_after"]["amount_minor"]),
                    "category": category,
                    "merchant": p.get("merchant"),
                    "channel": p.get("channel") or "OTHER",
                    "occurred_at": datetime.fromisoformat(p["posted_at"]),
                }
            )
        # Salary credits and large movements refresh the profile and recommendations.
        if category == "Salary" or int(p["amount"]["amount_minor"]) >= 1_00_000_00:
            await self._redis.sadd(DIRTY_KEY, str(cid))

    async def on_transfer(self, p: dict[str, Any], event_type: str) -> None:
        stage = {"TransferInitiated": 1}.get(event_type, 1)
        final = None
        status = p.get("to_status")
        if status in ("AUTHORISED", "SENT_TO_NETWORK", "COMPLETED"):
            stage = 2
        if status in ("COMPLETED", "CANCELLED", "BLOCKED", "REVERSED", "FAILED"):
            final = status
        async with self._store.unit() as tx:
            await tx.upsert_transfer_fact(
                UUID(p["transfer_id"]),
                UUID(p["customer_id"]),
                datetime.fromisoformat(p["occurred_at"])
                if p.get("occurred_at")
                else self._clock.now(),
                stage,
                final,
            )

    async def on_case(self, p: dict[str, Any], event_type: str) -> None:
        cid = UUID(p["customer_id"])
        async with self._store.unit() as tx:
            await tx.set_fraud_flag(cid, event_type != "CaseClosed", self._clock.now())
        await self._redis.sadd(DIRTY_KEY, str(cid))

    # profiles --------------------------------------------------------------
    async def compute_profile(self, cid: UUID, tx: IntelTx | None = None) -> dict[str, Any]:
        if tx is None:
            async with self._store.unit() as t:
                return await self.compute_profile(cid, t)
        now = self._clock.now()
        months = _month_aggs(await tx.monthly(cid), await tx.spend_by_category_month(cid))
        subject = self.subject_for(cid)
        sessions, views = await tx.engagement(subject, now - timedelta(days=30))
        prof = build_profile(months, await tx.balance_now(cid), sessions, views)
        stats = (
            await tx.one(
                """
            SELECT count(*) AS n, max(occurred_at) AS last,
              coalesce(sum(amount_minor) FILTER (WHERE direction = 'DR'
                AND category = 'Investments'), 0) AS inv,
              count(DISTINCT date_trunc('month', occurred_at)) AS months
            FROM intel.txn_facts WHERE customer_id = :c""",
                c=cid,
            )
            or {}
        )
        n_months = max(int(stats.get("months") or 0), 1)
        last = stats.get("last")
        extras = {
            "txn_per_month": round(int(stats.get("n") or 0) / n_months, 2),
            "recency_days": (now - last).days if last else 90,
            "investments_minor": int(stats.get("inv") or 0) // n_months,
            "existing_emis_minor": prof.existing_emis_minor,
            "salary_credits": prof.salary_credits,
            "monthly_spend": prof.monthly_spend,
            "monthly_income": prof.monthly_income,
        }
        row = {
            "customer_id": cid,
            "subject_id": subject,
            "computed_at": now,
            "monthly_income_minor": prof.monthly_income_minor,
            "income_regularity": prof.income_regularity,
            "monthly_spend_minor": prof.monthly_spend_minor,
            "savings_rate": prof.savings_rate,
            "spend_by_category": prof.spend_by_category,
            "balance_trend": prof.balance_trend,
            "idle_balance_minor": prof.idle_balance_minor,
            "engagement_score": prof.engagement_score,
            "product_interest": prof.product_interest,
            "health_score": prof.health_score,
            "health_factors": prof.health_factors,
            "extras": extras,
        }
        await tx.save_profile(row)
        return row

    # products --------------------------------------------------------------
    async def products(self, family: str | None = None) -> list[dict[str, Any]]:
        async with self._store.unit() as tx:
            rows = await tx.products()
        return [_jsonable(r) for r in rows if family is None or r["family"] == family]

    async def product(self, product_id: str) -> dict[str, Any]:
        for r in await self.products():
            if r["id"] == product_id:
                return r
        raise NotFound("product not found")

    # loans -----------------------------------------------------------------
    @staticmethod
    def emi_quote(
        principal_minor: int, rate_bps: int, months: int, schedule: bool = True
    ) -> dict[str, Any]:
        e = loans.emi(principal_minor, rate_bps, months)
        out: dict[str, Any] = {
            "emi": {"amount_minor": e, "currency": "INR"},
            "total_interest": {
                "amount_minor": loans.total_interest(principal_minor, rate_bps, months),
                "currency": "INR",
            },
            "total_payable": {
                "amount_minor": loans.total_interest(principal_minor, rate_bps, months)
                + principal_minor,
                "currency": "INR",
            },
        }
        if schedule:
            out["schedule"] = [
                asdict(i) for i in loans.amortisation(principal_minor, rate_bps, months)
            ]
        return out

    async def _loan_context(self, tx: IntelTx, cid: UUID) -> tuple[dict[str, Any], dict[str, Any]]:
        attrs = await tx.attributes(cid)
        if attrs is None:
            raise NotFound("customer not found")
        prof = await tx.profile(cid) or await self.compute_profile(cid, tx)
        return attrs, prof

    async def eligibility(
        self, p: Principal, product_id: str, amount_minor: int, months: int
    ) -> dict[str, Any]:
        me = await self.resolve(p)
        prod = await self.product(product_id)
        if prod["family"] != "LOAN":
            raise ValidationFailed("not a loan product")
        if not prod["min_amount_minor"] <= amount_minor <= prod["max_amount_minor"]:
            raise ValidationFailed("amount outside the product's range")
        if not prod["min_tenure_months"] <= months <= prod["max_tenure_months"]:
            raise ValidationFailed("tenure outside the product's range")
        async with self._store.unit() as tx:
            attrs, prof = await self._loan_context(tx, me.customer_id)
        extras = prof.get("extras") or {}
        el = loans.check_eligibility(
            age=int(attrs["age"]),
            monthly_income_minor=int(prof["monthly_income_minor"]),
            regular_income=loans.regular_income(list(extras.get("salary_credits", []))),
            existing_emis_minor=int(extras.get("existing_emis_minor", 0)),
            principal_minor=amount_minor,
            rate_bps=int(prod["rate_bps"]),
            months=months,
            requires_regular_income=bool(prod["eligibility"].get("requires_regular_income", True)),
        )
        return {
            "product_id": product_id,
            "eligible": el.eligible,
            "reasons": el.reasons,
            "foir_bps": el.foir_bps,
            "foir_limit_bps": el.foir_limit_bps,
            "max_eligible": {
                "amount_minor": min(el.max_principal_minor, int(prod["max_amount_minor"])),
                "currency": "INR",
            },
            "monthly_income": {
                "amount_minor": int(prof["monthly_income_minor"]),
                "currency": "INR",
            },
            **self.emi_quote(amount_minor, int(prod["rate_bps"]), months, schedule=True),
        }

    async def apply_loan(
        self, p: Principal, product_id: str, amount_minor: int, months: int
    ) -> dict[str, Any]:
        me = await self.resolve(p)
        result = await self.eligibility(p, product_id, amount_minor, months)
        if not result["eligible"]:
            raise ValidationFailed("not eligible for this amount", reasons=result["reasons"])
        prod = await self.product(product_id)
        now = self._clock.now()
        row = {
            "id": uuid7(),
            "customer_id": me.customer_id,
            "product_id": product_id,
            "amount_minor": amount_minor,
            "tenure_months": months,
            "rate_bps": int(prod["rate_bps"]),
            "emi_minor": result["emi"]["amount_minor"],
            "foir_bps": result["foir_bps"],
            "eligibility": {
                "foir_limit_bps": result["foir_limit_bps"],
                "max_eligible_minor": result["max_eligible"]["amount_minor"],
            },
            "status": "SUBMITTED",
            "submitted_at": now,
        }
        async with self._store.unit() as tx:
            await tx.insert_application(row)
            await tx.audit(
                "LOAN_APPLICATION_SUBMITTED",
                "loan_application",
                str(row["id"]),
                p.subject,
                now,
                {"product_id": product_id, "amount_minor": amount_minor, "months": months},
            )
        return self._application_view(row)

    @staticmethod
    def _application_view(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": str(r["id"]),
            "product_id": r["product_id"],
            "amount": {"amount_minor": int(r["amount_minor"]), "currency": "INR"},
            "tenure_months": r["tenure_months"],
            "rate_bps": r["rate_bps"],
            "emi": {"amount_minor": int(r["emi_minor"]), "currency": "INR"},
            "foir_bps": r["foir_bps"],
            "status": r["status"],
            "submitted_at": _jsonable(r["submitted_at"]),
        }

    async def applications(self, p: Principal) -> list[dict[str, Any]]:
        me = await self.resolve(p)
        async with self._store.unit() as tx:
            return [self._application_view(r) for r in await tx.applications(me.customer_id)]

    # risk profile / investments ------------------------------------------
    @staticmethod
    def questionnaire() -> dict[str, Any]:
        return {"questions": investing.QUESTIONS, "disclaimer": investing.DISCLAIMER}

    async def submit_risk_profile(self, p: Principal, answers: dict[str, int]) -> dict[str, Any]:
        me = await self.resolve(p)
        try:
            rp = investing.score_answers(answers)
        except ValueError as exc:
            raise ValidationFailed(str(exc)) from exc
        now = self._clock.now()
        async with self._store.unit() as tx:
            await tx.insert_risk_profile(
                {
                    "id": uuid7(),
                    "customer_id": me.customer_id,
                    "answers": answers,
                    "score": rp.score,
                    "category": rp.category,
                    "valid_until": now + timedelta(days=365),
                    "created_at": now,
                }
            )
            await tx.audit(
                "RISK_PROFILE_SUBMITTED",
                "risk_profile",
                str(me.customer_id),
                p.subject,
                now,
                {"score": rp.score, "category": rp.category},
            )
        await self._redis.sadd(DIRTY_KEY, str(me.customer_id))
        await self.refresh(me.customer_id)
        return await self.risk_profile(p)

    async def risk_profile(self, p: Principal) -> dict[str, Any]:
        me = await self.resolve(p)
        now = self._clock.now()
        async with self._store.unit() as tx:
            rp = await tx.risk_profile(me.customer_id, now)
            prof = await tx.profile(me.customer_id)
        extras = (prof or {}).get("extras") or {}
        surplus = investing.investable_surplus(
            list(extras.get("monthly_income", [])),
            list(extras.get("monthly_spend", [])),
            int((prof or {}).get("idle_balance_minor", 0)),
        )
        if rp is None:
            return {
                "profile": None,
                "investable_surplus": {"amount_minor": surplus, "currency": "INR"},
                "allocation": [],
                "disclaimer": investing.DISCLAIMER,
            }
        return {
            "profile": {
                "score": rp["score"],
                "category": rp["category"],
                "max_product_risk": investing.max_risk_for(rp["category"]),
                "valid_until": _jsonable(rp["valid_until"]),
                "created_at": _jsonable(rp["created_at"]),
            },
            "investable_surplus": {"amount_minor": surplus, "currency": "INR"},
            "allocation": investing.allocation(rp["category"], surplus),
            "disclaimer": investing.DISCLAIMER,
        }

    # recommendations -------------------------------------------------------
    def reset_affinity(self) -> None:
        """Segments or holdings changed (nightly): relearn segment affinity on next use."""
        self._affinity = None

    async def _segment_affinity(self, tx: IntelTx, segment: str | None) -> dict[str, float]:
        if self._affinity is None:
            self._affinity = segment_affinity(await tx.segment_adoption())
        return self._affinity.get(segment or "", {})

    async def _customer(self, tx: IntelTx, cid: UUID) -> Customer | None:
        attrs = await tx.attributes(cid)
        if attrs is None:
            return None
        now = self._clock.now()
        prof = await tx.profile(cid) or await self.compute_profile(cid, tx)
        extras = prof.get("extras") or {}
        rp = await tx.risk_profile(cid, now)
        _, views = await tx.engagement(attrs["subject_id"], now - timedelta(days=30))
        return Customer(
            customer_id=str(cid),
            age=int(attrs["age"]),
            employment_type=attrs["employment_type"],
            income_band=attrs["income_band"],
            monthly_income_minor=int(prof["monthly_income_minor"]),
            income_regularity=float(prof["income_regularity"]),
            savings_rate=float(prof["savings_rate"]),
            idle_balance_minor=int(prof["idle_balance_minor"]),
            existing_emis_minor=int(extras.get("existing_emis_minor", 0)),
            salary_credits=list(extras.get("salary_credits", [])),
            surplus_minor=investing.investable_surplus(
                list(extras.get("monthly_income", [])),
                list(extras.get("monthly_spend", [])),
                int(prof["idle_balance_minor"]),
            ),
            segment_code=prof.get("segment_code"),
            risk_category=rp["category"] if rp else None,
            product_views=views,
            held=await tx.holdings(cid),
            dismissed=await tx.dismissals(cid, now - timedelta(days=30)),
            open_fraud_case=await tx.fraud_flag(cid),
            affinity=await self._segment_affinity(tx, prof.get("segment_code")),
        )

    async def refresh(
        self, cid: UUID, products: list[dict[str, Any]] | None = None, tx: IntelTx | None = None
    ) -> list[dict[str, Any]]:
        """Recompute and store recommendations for one consenting customer."""
        if tx is None:
            async with self._store.unit() as t:
                rows = await self.refresh(cid, products, t)
            await self._redis.delete(RECO_KEY.format(cid))
            return rows
        started = time.perf_counter()
        products = products if products is not None else await tx.products()
        cust = await self._customer(tx, cid)
        now = self._clock.now()
        recs = recommend(products, cust, now) if cust else []
        rows = [
            {
                "id": uuid7(),
                "customer_id": cid,
                "product_id": r.product_id,
                "rank": i + 1,
                "score": r.score,
                "reasons": r.reasons,
                "personalised": True,
                "generated_at": now,
                "expires_at": now + self._ttl,
            }
            for i, r in enumerate(recs)
        ]
        await tx.replace_recommendations(cid, rows)
        RECO_LATENCY.observe(time.perf_counter() - started)
        return rows

    def _reco_view(
        self, rows: list[dict[str, Any]], products: dict[str, dict[str, Any]], personalised: bool
    ) -> dict[str, Any]:
        items = []
        for r in rows:
            prod = products.get(r["product_id"], {})
            items.append(
                {
                    "id": str(r["id"]) if r.get("id") else None,
                    "product_id": r["product_id"],
                    "name": prod.get("name"),
                    "family": prod.get("family"),
                    "rank": r["rank"],
                    "score": r["score"],
                    "reasons": r["reasons"],
                    "personalised": personalised,
                    "label": None if personalised else "Not personalised",
                }
            )
        return {
            "personalised": personalised,
            "items": items,
            "generated_at": _jsonable(rows[0]["generated_at"]) if rows else None,
        }

    async def recommendations(self, p: Principal) -> dict[str, Any]:
        me = await self.resolve(p)
        key = RECO_KEY.format(me.customer_id)
        if not await self.has_consent(me.customer_id, "PERSONALISATION"):
            prods = await self.products()
            np_recs: list[Rec] = non_personalised(prods)
            RECO_SERVED.labels("non_personalised").inc()
            return self._reco_view(
                [
                    {
                        "id": None,
                        "product_id": r.product_id,
                        "rank": i + 1,
                        "score": r.score,
                        "reasons": r.reasons,
                        "generated_at": None,
                    }
                    for i, r in enumerate(np_recs)
                ],
                {x["id"]: x for x in prods},
                personalised=False,
            )
        if (cached := await self._redis.get(key)) is not None:
            RECO_SERVED.labels("cache").inc()
            body: dict[str, Any] = json.loads(cached)
            return body
        async with self._store.unit() as tx:
            rows = await tx.stored_recommendations(me.customer_id, self._clock.now())
            source = "db"
            if not rows:
                rows = await self.refresh(me.customer_id, tx=tx)
                source = "computed"
            by_id = {x["id"]: x for x in await tx.products()}
        view = self._reco_view(rows, by_id, personalised=True)
        await self._redis.set(key, json.dumps(view), ex=int(self._ttl.total_seconds()))
        RECO_SERVED.labels(source).inc()
        return view

    async def feedback(self, p: Principal, rec_id: UUID, ftype: str, reason: str | None) -> None:
        me = await self.resolve(p)
        if ftype not in FEEDBACK_TYPES:
            raise ValidationFailed("unknown feedback type")
        now = self._clock.now()
        async with self._store.unit() as tx:
            rec = await tx.recommendation(rec_id, me.customer_id)
            if rec is None:
                raise NotFound("recommendation not found")
            await tx.insert_feedback(
                {
                    "id": uuid7(),
                    "recommendation_id": rec_id,
                    "customer_id": me.customer_id,
                    "product_id": rec["product_id"],
                    "type": ftype,
                    "reason": reason,
                    "occurred_at": now,
                }
            )
            await tx.emit(
                Streams.RECOMMENDATIONS,
                "RecommendationFeedback",
                {
                    "recommendation_id": str(rec_id),
                    "product_id": rec["product_id"],
                    "type": ftype,
                    "occurred_at": now.isoformat(),
                },
                subject_id=me.subject_id,
            )
        if ftype == "DISMISS":
            await self.refresh(me.customer_id)

    # insights ----------------------------------------------------------------
    async def insights_summary(self, p: Principal) -> dict[str, Any]:
        me = await self.resolve(p)
        async with self._store.unit() as tx:
            prof = await tx.profile(me.customer_id) or await self.compute_profile(
                me.customer_id, tx
            )
            seg = None
            if prof.get("segment_code"):
                seg = await tx.one(
                    "SELECT code, name, description FROM intel.segments WHERE code = :c",
                    c=prof["segment_code"],
                )
        return {
            "health_score": prof["health_score"],
            "health_factors": prof["health_factors"],
            "monthly_income": {
                "amount_minor": int(prof["monthly_income_minor"]),
                "currency": "INR",
            },
            "monthly_spend": {"amount_minor": int(prof["monthly_spend_minor"]), "currency": "INR"},
            "savings_rate": prof["savings_rate"],
            "idle_balance": {"amount_minor": int(prof["idle_balance_minor"]), "currency": "INR"},
            "segment": seg,
            "computed_at": _jsonable(prof["computed_at"]),
        }

    async def spending(self, p: Principal) -> dict[str, Any]:
        me = await self.resolve(p)
        async with self._store.unit() as tx:
            rows = await tx.spend_by_category_month(me.customer_id)
            monthly = await tx.monthly(me.customer_id)
        return {
            "by_category_month": [
                {
                    "month": r["month"].isoformat(),
                    "category": r["category"],
                    "amount": {"amount_minor": int(r["amount_minor"]), "currency": "INR"},
                }
                for r in rows
            ],
            "income_vs_spend": [
                {
                    "month": r["m"].date().isoformat()
                    if isinstance(r["m"], datetime)
                    else str(r["m"]),
                    "income": {"amount_minor": int(r["income"]), "currency": "INR"},
                    "spend": {"amount_minor": int(r["spend"]), "currency": "INR"},
                }
                for r in monthly
            ],
        }

    # privacy -----------------------------------------------------------------
    async def export(self, p: Principal) -> dict[str, Any]:
        me = await self.resolve(p)
        now = self._clock.now()
        async with self._store.unit() as tx:
            data = await tx.export(me.customer_id)
            data["clickstream_event_count"] = int(
                (
                    await tx.one(
                        "SELECT count(*) AS n FROM intel.clickstream_events WHERE subject_id = :s",
                        s=me.subject_id,
                    )
                    or {"n": 0}
                )["n"]
            )
            await tx.audit("PRIVACY_EXPORT", "customer", str(me.customer_id), p.subject, now)
        data.pop("attributes", None)  # internal pseudonymous keys are not customer data
        result: dict[str, Any] = _jsonable({"generated_at": now, **data})
        return result
