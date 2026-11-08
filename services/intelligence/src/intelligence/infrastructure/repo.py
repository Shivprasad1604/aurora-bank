"""SQL data access for the intel schema."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.clock import Clock
from pbip_common.events import Streams
from pbip_common.ids import uuid7
from pbip_common.outbox import OutboxWriter, outbox_table, processed_events_table
from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_md = MetaData()
OUTBOX = outbox_table(_md, "intel")
PROCESSED = processed_events_table(_md, "intel")


def _rows(res: Any) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in res]


class IntelTx:
    def __init__(self, s: AsyncSession, outbox: OutboxWriter) -> None:
        self.s = s
        self._outbox = outbox

    async def q(self, sql: str, **p: Any) -> list[dict[str, Any]]:
        return _rows(await self.s.execute(text(sql), p))

    async def one(self, sql: str, **p: Any) -> dict[str, Any] | None:
        rows = await self.q(sql, **p)
        return rows[0] if rows else None

    async def x(self, sql: str, **p: Any) -> int:
        res = await self.s.execute(text(sql), p)
        return int(getattr(res, "rowcount", 0) or 0)

    async def emit(
        self,
        stream: str,
        event_type: str,
        payload: dict[str, Any],
        customer_id: str | None = None,
        subject_id: str | None = None,
    ) -> None:
        await self._outbox.add(
            self.s, stream, event_type, payload, customer_id=customer_id, subject_id=subject_id
        )

    async def audit(
        self,
        action: str,
        entity_type: str,
        entity_id: str,
        actor_id: str,
        now: datetime,
        after: dict[str, Any] | None = None,
        actor_type: str = "CUSTOMER",
    ) -> None:
        """State changes go to the single audit writer in payments_core (hash chain)."""
        await self.emit(
            Streams.AUDIT,
            "AuditEvent",
            {
                "id": str(uuid7()),
                "occurred_at": now.isoformat(),
                "actor_type": actor_type,
                "actor_id": actor_id,
                "action": action,
                "entity_type": entity_type,
                "entity_id": entity_id,
                "before": None,
                "after": after,
            },
        )

    async def mark_processed(self, event_id: UUID, consumer: str, now: datetime) -> bool:
        res = await self.s.execute(
            text("INSERT INTO intel.processed_events VALUES (:e, :c, :t) ON CONFLICT DO NOTHING"),
            {"e": event_id, "c": consumer, "t": now},
        )
        return bool(getattr(res, "rowcount", 0))

    # attributes / consent ------------------------------------------------
    async def customer_by_sub(self, sub: str) -> dict[str, Any] | None:
        return await self.one(
            "SELECT customer_id, subject_id FROM intel.customer_attributes WHERE auth_sub = :s",
            s=sub,
        )

    async def attributes(self, cid: UUID) -> dict[str, Any] | None:
        return await self.one(
            "SELECT * FROM intel.customer_attributes WHERE customer_id = :c", c=cid
        )

    async def consent_rows(self, cid: UUID) -> list[dict[str, Any]]:
        return await self.q(
            "SELECT * FROM intel.consents WHERE customer_id = :c ORDER BY granted_at DESC, id DESC",
            c=cid,
        )

    async def insert_consent(
        self, cid: UUID, purpose: str, granted: bool, notice: str, now: datetime
    ) -> None:
        await self.x(
            "INSERT INTO intel.consents (id, customer_id, purpose, granted, "
            "notice_version, granted_at, withdrawn_at) VALUES (:i, :c, :p, :g, :n, :t, "
            ":w)",
            i=uuid7(),
            c=cid,
            p=purpose,
            g=granted,
            n=notice,
            t=now,
            w=None if granted else now,
        )

    # clickstream ---------------------------------------------------------
    async def insert_clicks(self, rows: list[dict[str, Any]]) -> None:
        if rows:
            await self.s.execute(
                text(
                    "INSERT INTO intel.clickstream_events (event_id, subject_id, session_id, "
                    "event_name, page, element_id, product_id, recommendation_id, properties, "
                    "device_type, truncated_ip, occurred_at, received_at) VALUES (:event_id, "
                    ":subject_id, :session_id, :event_name, :page, :element_id, :product_id, "
                    ":recommendation_id, CAST(:properties AS jsonb), :device_type, :truncated_ip, "
                    ":occurred_at, :received_at) ON CONFLICT DO NOTHING"
                ),
                [{**r, "properties": json.dumps(r.get("properties") or {})} for r in rows],
            )

    async def purge_withdrawn_clickstream(self) -> int:
        return await self.x("""
            DELETE FROM intel.clickstream_events e USING intel.customer_attributes a
            WHERE e.subject_id = a.subject_id AND EXISTS (
              SELECT 1 FROM intel.consents c WHERE c.customer_id = a.customer_id
                AND c.purpose = 'ANALYTICS'
                AND c.granted_at = (SELECT max(granted_at) FROM intel.consents c2
                                    WHERE c2.customer_id = a.customer_id
                                      AND c2.purpose = 'ANALYTICS')
                AND NOT c.granted)""")

    # facts ---------------------------------------------------------------
    async def insert_txn(self, row: dict[str, Any]) -> None:
        await self.x(
            "INSERT INTO intel.txn_facts VALUES (:txn_id, :customer_id, :subject_id, "
            ":account_id, :direction, :amount_minor, :balance_after_minor, :category, "
            ":merchant, :channel, :occurred_at) ON CONFLICT DO NOTHING",
            **row,
        )

    async def upsert_transfer_fact(
        self, tid: UUID, cid: UUID, at: datetime, stage: int, final: str | None
    ) -> None:
        await self.x(
            """
            INSERT INTO intel.transfer_facts VALUES (:t, :c, :a, :s, :f)
            ON CONFLICT (transfer_id) DO UPDATE SET
              max_stage = greatest(intel.transfer_facts.max_stage, excluded.max_stage),
              final_status = coalesce(excluded.final_status, intel.transfer_facts.final_status)
        """,
            t=tid,
            c=cid,
            a=at,
            s=stage,
            f=final,
        )

    async def set_fraud_flag(self, cid: UUID, open_case: bool, now: datetime) -> None:
        await self.x(
            "INSERT INTO intel.customer_flags VALUES (:c, :o, :t) ON CONFLICT "
            "(customer_id) DO UPDATE SET open_fraud_case = :o, updated_at = :t",
            c=cid,
            o=open_case,
            t=now,
        )

    # profiles / segments -------------------------------------------------
    async def monthly(self, cid: UUID) -> list[dict[str, Any]]:
        return await self.q(
            """
            SELECT date_trunc('month', occurred_at AT TIME ZONE 'Asia/Kolkata') AS m,
              coalesce(sum(amount_minor) FILTER (WHERE direction = 'CR'
                  AND category NOT IN ('Transfers','Refunds')), 0)::bigint AS income,
              coalesce(sum(amount_minor) FILTER (WHERE direction = 'CR'
                  AND category = 'Salary'), 0)::bigint AS salary_like,
              coalesce(sum(amount_minor) FILTER (WHERE direction = 'DR'
                  AND category NOT IN ('Transfers','Investments')), 0)::bigint AS spend,
              coalesce(sum(amount_minor) FILTER (WHERE direction = 'DR'
                  AND category = 'EMI'), 0)::bigint
                  AS emi,
              (array_agg(balance_after_minor ORDER BY occurred_at DESC))[1] AS end_balance
            FROM intel.txn_facts WHERE customer_id = :c GROUP BY 1 ORDER BY 1""",
            c=cid,
        )

    async def spend_by_category_month(self, cid: UUID) -> list[dict[str, Any]]:
        return await self.q(
            """
            SELECT date_trunc('month', occurred_at AT TIME ZONE 'Asia/Kolkata')::date AS month,
                   category, sum(amount_minor)::bigint AS amount_minor
            FROM intel.txn_facts WHERE customer_id = :c AND direction = 'DR'
              AND category NOT IN ('Transfers','Investments')
            GROUP BY 1, 2 ORDER BY 1, 2""",
            c=cid,
        )

    async def balance_now(self, cid: UUID) -> int:
        r = await self.one(
            """
            SELECT coalesce(sum(b), 0)::bigint AS bal FROM (
              SELECT DISTINCT ON (account_id) balance_after_minor AS b FROM intel.txn_facts
              WHERE customer_id = :c ORDER BY account_id, occurred_at DESC) x""",
            c=cid,
        )
        return int(r["bal"]) if r else 0

    async def engagement(self, subject: str, since: datetime) -> tuple[int, dict[str, int]]:
        r = await self.one(
            "SELECT count(DISTINCT session_id) AS s FROM intel.clickstream_events "
            "WHERE subject_id = :s AND occurred_at >= :t",
            s=subject,
            t=since,
        )
        views = await self.q(
            "SELECT product_id, count(*) AS n FROM intel.clickstream_events "
            "WHERE subject_id = :s AND event_name = 'product_view' "
            "AND occurred_at >= :t GROUP BY 1",
            s=subject,
            t=since,
        )
        return int(r["s"]) if r else 0, {v["product_id"]: int(v["n"]) for v in views}

    async def save_profile(self, row: dict[str, Any]) -> None:
        cols = list(row)
        jsons = {"spend_by_category", "product_interest", "health_factors", "extras"}
        vals = ", ".join(f"CAST(:{k} AS jsonb)" if k in jsons else f":{k}" for k in cols)
        upd = ", ".join(f"{k} = excluded.{k}" for k in cols if k != "customer_id")
        await self.x(
            f"INSERT INTO intel.behaviour_profiles ({', '.join(cols)}) VALUES ({vals}) "  # noqa: S608  # nosec B608 (identifiers from code, values bound)
            f"ON CONFLICT (customer_id) DO UPDATE SET {upd}",
            **{k: json.dumps(v) if k in jsons else v for k, v in row.items()},
        )

    async def profile(self, cid: UUID) -> dict[str, Any] | None:
        return await self.one(
            "SELECT * FROM intel.behaviour_profiles WHERE customer_id = :c", c=cid
        )

    async def all_profiles(self) -> list[dict[str, Any]]:
        return await self.q("SELECT * FROM intel.behaviour_profiles ORDER BY customer_id")

    async def replace_segments(
        self, rows: list[dict[str, Any]], assignments: dict[UUID, str]
    ) -> None:
        await self.x("DELETE FROM intel.segments")
        for r in rows:
            await self.x(
                "INSERT INTO intel.segments VALUES (:code, :name, :description, "
                "CAST(:centroid AS jsonb), :size, :model_version, :computed_at)",
                **{**r, "centroid": json.dumps(r["centroid"])},
            )
        for cid, code in assignments.items():
            await self.x(
                "UPDATE intel.behaviour_profiles SET segment_code = :s WHERE customer_id = :c",
                s=code,
                c=cid,
            )

    # products / holdings / risk profiles --------------------------------
    async def products(self) -> list[dict[str, Any]]:
        return await self.q("SELECT * FROM intel.products ORDER BY family, id")

    async def upsert_product(self, p: dict[str, Any]) -> None:
        await self.x(
            """
            INSERT INTO intel.products VALUES (:id, :family, :subtype, :name, :description,
              :risk_level, :rate_bps, :min_amount_minor, :max_amount_minor, :min_tenure_months,
              :max_tenure_months, :lock_in_months, :tax_benefit, CAST(:eligibility AS jsonb),
              'ACTIVE')
            ON CONFLICT (id) DO UPDATE SET name = excluded.name, rate_bps = excluded.rate_bps,
              description = excluded.description, eligibility = excluded.eligibility,
              risk_level = excluded.risk_level""",
            **{**p, "eligibility": json.dumps(p.get("eligibility") or {})},
        )

    async def holdings(self, cid: UUID) -> set[str]:
        return {
            r["product_id"]
            for r in await self.q(
                "SELECT product_id FROM intel.customer_products WHERE customer_id = :c "
                "AND status = 'ACTIVE'",
                c=cid,
            )
        }

    async def risk_profile(self, cid: UUID, now: datetime) -> dict[str, Any] | None:
        return await self.one(
            "SELECT * FROM intel.risk_profiles WHERE customer_id = :c "
            "AND valid_until > :t ORDER BY created_at DESC LIMIT 1",
            c=cid,
            t=now,
        )

    async def insert_risk_profile(self, row: dict[str, Any]) -> None:
        await self.x(
            "INSERT INTO intel.risk_profiles VALUES (:id, :customer_id, "
            "CAST(:answers AS jsonb), :score, :category, :valid_until, :created_at)",
            **{**row, "answers": json.dumps(row["answers"])},
        )

    async def fraud_flag(self, cid: UUID) -> bool:
        r = await self.one(
            "SELECT open_fraud_case FROM intel.customer_flags WHERE customer_id = :c", c=cid
        )
        return bool(r and r["open_fraud_case"])

    async def segment_adoption(self) -> dict[str, dict[str, float]]:
        """segment → product → share of the segment holding or applying for the product."""
        rows = await self.q("""
            WITH pos AS (
              SELECT customer_id, product_id FROM intel.customer_products
              UNION SELECT customer_id, product_id FROM intel.recommendation_feedback
              WHERE type = 'APPLY'),
            seg AS (SELECT segment_code, count(*) AS n FROM intel.behaviour_profiles
                    WHERE segment_code IS NOT NULL GROUP BY 1)
            SELECT p.segment_code, pos.product_id, count(*)::float / seg.n AS rate
            FROM pos JOIN intel.behaviour_profiles p USING (customer_id)
            JOIN seg USING (segment_code) GROUP BY 1, 2, seg.n""")
        out: dict[str, dict[str, float]] = {}
        for row in rows:
            out.setdefault(row["segment_code"], {})[row["product_id"]] = float(row["rate"])
        return out

    # recommendations -----------------------------------------------------
    async def dismissals(self, cid: UUID, since: datetime) -> dict[str, datetime]:
        rows = await self.q(
            "SELECT product_id, max(occurred_at) AS at FROM "
            "intel.recommendation_feedback WHERE customer_id = :c AND "
            "type = 'DISMISS' AND occurred_at >= :t GROUP BY 1",
            c=cid,
            t=since,
        )
        return {r["product_id"]: r["at"] for r in rows}

    async def replace_recommendations(self, cid: UUID, rows: list[dict[str, Any]]) -> None:
        await self.x("DELETE FROM intel.recommendations WHERE customer_id = :c", c=cid)
        for r in rows:
            await self.x(
                "INSERT INTO intel.recommendations VALUES (:id, :customer_id, "
                ":product_id, :rank, :score, CAST(:reasons AS jsonb), :personalised, "
                ":generated_at, :expires_at)",
                **{**r, "reasons": json.dumps(r["reasons"])},
            )

    async def recommendation(self, rid: UUID, cid: UUID) -> dict[str, Any] | None:
        return await self.one(
            "SELECT * FROM intel.recommendations WHERE id = :r AND customer_id = :c", r=rid, c=cid
        )

    async def insert_feedback(self, row: dict[str, Any]) -> None:
        await self.x(
            "INSERT INTO intel.recommendation_feedback VALUES (:id, :recommendation_id, "
            ":customer_id, :product_id, :type, :reason, :occurred_at)",
            **row,
        )

    async def insert_application(self, row: dict[str, Any]) -> None:
        await self.x(
            "INSERT INTO intel.loan_applications VALUES (:id, :customer_id, :product_id, "
            ":amount_minor, :tenure_months, :rate_bps, :emi_minor, :foir_bps, "
            "CAST(:eligibility AS jsonb), :status, :submitted_at)",
            **{**row, "eligibility": json.dumps(row["eligibility"])},
        )

    async def applications(self, cid: UUID) -> list[dict[str, Any]]:
        return await self.q(
            "SELECT * FROM intel.loan_applications WHERE customer_id = :c "
            "ORDER BY submitted_at DESC",
            c=cid,
        )

    async def stored_recommendations(self, cid: UUID, now: datetime) -> list[dict[str, Any]]:
        return await self.q(
            "SELECT * FROM intel.recommendations WHERE customer_id = :c AND "
            "expires_at > :t ORDER BY rank",
            c=cid,
            t=now,
        )

    async def consenting(self, purpose: str) -> list[UUID]:
        rows = await self.q(
            """
            SELECT DISTINCT ON (customer_id) customer_id, granted FROM intel.consents
            WHERE purpose = :p ORDER BY customer_id, granted_at DESC, id DESC""",
            p=purpose,
        )
        return [r["customer_id"] for r in rows if r["granted"]]

    # analytics (staff dashboards; every number has a reference query in tests) ---------
    async def view(self, name: str, order: str, limit: int = 400) -> list[dict[str, Any]]:
        allowed = {
            "v_daily_engagement",
            "v_transfer_funnel",
            "v_spend_by_segment_category_month",
            "v_product_affinity",
            "v_reco_performance_daily",
        }
        if name not in allowed:
            raise ValueError(name)
        return await self.q(f"SELECT * FROM intel.{name} ORDER BY {order} LIMIT :n", n=limit)  # noqa: S608  # nosec B608 (identifiers from code, values bound)

    async def active_users(self, since: datetime, until: datetime) -> int:
        r = await self.one(
            "SELECT count(DISTINCT subject_id) AS n FROM intel.clickstream_events "
            "WHERE occurred_at >= :a AND occurred_at < :b",
            a=since,
            b=until,
        )
        return int(r["n"]) if r else 0

    async def session_stats(self, since: datetime) -> dict[str, Any]:
        r = await self.one(
            """
            WITH s AS (SELECT subject_id, session_id,
                         extract(epoch FROM max(occurred_at) - min(occurred_at)) AS secs
                       FROM intel.clickstream_events WHERE occurred_at >= :t GROUP BY 1, 2)
            SELECT count(*) AS sessions, count(DISTINCT subject_id) AS users,
                   coalesce(avg(secs), 0) AS avg_secs FROM s""",
            t=since,
        )
        return r or {"sessions": 0, "users": 0, "avg_secs": 0}

    async def feature_adoption(self, since: datetime) -> list[dict[str, Any]]:
        return await self.q(
            """
            SELECT split_part(page, '/', 3) AS feature, count(DISTINCT subject_id) AS users
            FROM intel.clickstream_events WHERE event_name = 'page_view' AND occurred_at >= :t
              AND page LIKE '/app/%' GROUP BY 1 ORDER BY 2 DESC, 1""",
            t=since,
        )

    async def income_vs_spend(self) -> list[dict[str, Any]]:
        return await self.q("""
            SELECT date_trunc('month', occurred_at AT TIME ZONE 'Asia/Kolkata')::date AS month,
              sum(amount_minor) FILTER (WHERE direction = 'CR' AND category NOT IN
                ('Transfers','Refunds'))::bigint AS income_minor,
              sum(amount_minor) FILTER (WHERE direction = 'DR' AND category NOT IN
                ('Transfers','Investments'))::bigint AS spend_minor
            FROM intel.txn_facts GROUP BY 1 ORDER BY 1""")

    async def segments(self) -> list[dict[str, Any]]:
        return await self.q(
            "SELECT code, name, description, size, model_version, computed_at "
            "FROM intel.segments ORDER BY size DESC, code"
        )

    async def reco_performance(self) -> list[dict[str, Any]]:
        return await self.q("""
            SELECT f.product_id,
              count(*) FILTER (WHERE type = 'IMPRESSION') AS impressions,
              count(*) FILTER (WHERE type = 'CLICK') AS clicks,
              count(*) FILTER (WHERE type = 'DISMISS') AS dismissals,
              count(*) FILTER (WHERE type = 'APPLY') AS applications
            FROM intel.recommendation_feedback f GROUP BY 1 ORDER BY 1""")

    # privacy export ------------------------------------------------------
    async def export(self, cid: UUID) -> dict[str, Any]:
        return {
            "attributes": await self.attributes(cid),
            "consents": await self.consent_rows(cid),
            "profile": await self.profile(cid),
            "risk_profiles": await self.q(
                "SELECT * FROM intel.risk_profiles WHERE customer_id = :c ORDER BY created_at",
                c=cid,
            ),
            "recommendations": await self.q(
                "SELECT * FROM intel.recommendations WHERE customer_id = :c ORDER BY rank", c=cid
            ),
            "recommendation_feedback": await self.q(
                "SELECT * FROM intel.recommendation_feedback WHERE customer_id = :c "
                "ORDER BY occurred_at",
                c=cid,
            ),
            "loan_applications": await self.applications(cid),
            "products": await self.q(
                "SELECT * FROM intel.customer_products WHERE customer_id = :c ORDER BY product_id",
                c=cid,
            ),
        }


class IntelStore:
    def __init__(self, sm: async_sessionmaker[AsyncSession], clock: Clock) -> None:
        self._sm = sm
        self._outbox = OutboxWriter(OUTBOX, "intelligence", clock)

    @asynccontextmanager
    async def unit(self) -> AsyncIterator[IntelTx]:
        async with self._sm() as s, s.begin():
            yield IntelTx(s, self._outbox)
