"""Persistence for assistant conversations, messages, feedback and eval runs."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.ids import uuid7
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker


def _rows(res: Any) -> list[dict[str, Any]]:
    return [dict(r._mapping) for r in res]


class AssistantStore:
    def __init__(self, sm: async_sessionmaker[AsyncSession]) -> None:
        self._sm = sm

    async def _q(self, sql: str, **p: Any) -> list[dict[str, Any]]:
        async with self._sm() as s, s.begin():
            return _rows(await s.execute(text(sql), p))

    async def _x(self, sql: str, **p: Any) -> int:
        async with self._sm() as s, s.begin():
            return int(getattr(await s.execute(text(sql), p), "rowcount", 0) or 0)

    async def create_conversation(
        self, cid: UUID, now: datetime, retained_until: datetime, title: str
    ) -> dict[str, Any]:
        cid_ = uuid7()
        await self._x(
            "INSERT INTO assistant.conversations (id, customer_id, started_at, "
            "last_message_at, retained_until, title) VALUES (:i, :c, :t, :t, :r, :n)",
            i=cid_,
            c=cid,
            t=now,
            r=retained_until,
            n=title[:80],
        )
        conv = await self.conversation(cid_, cid)
        assert conv is not None
        return conv

    async def conversation(self, conv_id: UUID, cid: UUID) -> dict[str, Any] | None:
        rows = await self._q(
            "SELECT * FROM assistant.conversations WHERE id = :i AND "
            "customer_id = :c AND deleted_at IS NULL",
            i=conv_id,
            c=cid,
        )
        return rows[0] if rows else None

    async def conversations(self, cid: UUID, limit: int = 20) -> list[dict[str, Any]]:
        return await self._q(
            "SELECT id, title, started_at, last_message_at, turns FROM "
            "assistant.conversations WHERE customer_id = :c AND deleted_at IS "
            "NULL ORDER BY last_message_at DESC LIMIT :n",
            c=cid,
            n=limit,
        )

    async def history(self, conv_id: UUID, limit: int = 8) -> list[dict[str, Any]]:
        rows = await self._q(
            "SELECT role, content_redacted FROM assistant.messages WHERE "
            "conversation_id = :i AND content_redacted IS NOT NULL ORDER BY "
            "created_at DESC LIMIT :n",
            i=conv_id,
            n=limit,
        )
        return list(reversed(rows))

    async def messages(self, conv_id: UUID) -> list[dict[str, Any]]:
        return await self._q(
            "SELECT id, role, content_redacted, tool_calls, citations, "
            "created_at FROM assistant.messages WHERE conversation_id = :i "
            "ORDER BY created_at",
            i=conv_id,
        )

    async def save_turn(
        self,
        conv_id: UUID,
        now: datetime,
        user: dict[str, Any],
        assistant: dict[str, Any],
        title: str | None,
    ) -> None:
        async with self._sm() as s, s.begin():
            for m in (user, assistant):
                await s.execute(
                    text(
                        "INSERT INTO assistant.messages (id, conversation_id, role, "
                        "content_redacted, "
                        "tool_calls, latency_ms, tokens_in, tokens_out, model, guardrail_flags, "
                        "citations, category, created_at) VALUES (:id, :conv, :role, :content, "
                        "CAST(:tools AS jsonb), :lat, :tin, :tout, :model, CAST(:flags AS jsonb), "
                        "CAST(:cit AS jsonb), :cat, :at)"
                    ),
                    {
                        "id": m["id"],
                        "conv": conv_id,
                        "role": m["role"],
                        "content": m["content"],
                        "tools": json.dumps(m.get("tool_calls", [])),
                        "lat": m.get("latency_ms"),
                        "tin": m.get("tokens_in", 0),
                        "tout": m.get("tokens_out", 0),
                        "model": m.get("model"),
                        "flags": json.dumps(m.get("flags", {})),
                        "cit": json.dumps(m.get("citations", [])),
                        "cat": m.get("category"),
                        "at": m["at"],
                    },
                )
            await s.execute(
                text(
                    "UPDATE assistant.conversations SET turns = turns + 1, last_message_at = :t, "
                    "title = CASE WHEN turns = 0 AND CAST(:n AS text) IS NOT NULL "
                    "THEN CAST(:n AS text) "
                    "ELSE title END "
                    "WHERE id = :i"
                ),
                {"t": now, "i": conv_id, "n": title},
            )

    async def delete_conversation(self, conv_id: UUID, cid: UUID, now: datetime) -> bool:
        # Content is removed at once; the metadata row stays for turn statistics.
        async with self._sm() as s, s.begin():
            res = await s.execute(
                text(
                    "UPDATE assistant.conversations SET deleted_at = :t, title = 'Deleted' "
                    "WHERE id = :i AND customer_id = :c AND deleted_at IS NULL"
                ),
                {"t": now, "i": conv_id, "c": cid},
            )
            if not getattr(res, "rowcount", 0):
                return False
            await s.execute(
                text(
                    "UPDATE assistant.messages SET content_redacted = NULL "
                    "WHERE conversation_id = :i"
                ),
                {"i": conv_id},
            )
        return True

    async def message_owner(self, msg_id: UUID) -> UUID | None:
        rows = await self._q(
            "SELECT c.customer_id FROM assistant.messages m JOIN "
            "assistant.conversations c ON c.id = m.conversation_id WHERE "
            "m.id = :i AND m.role = 'assistant'",
            i=msg_id,
        )
        return rows[0]["customer_id"] if rows else None

    async def feedback(self, msg_id: UUID, rating: str, comment: str | None, now: datetime) -> None:
        await self._x(
            "INSERT INTO assistant.feedback VALUES (:m, :r, :c, :t) ON CONFLICT "
            "(message_id) DO UPDATE SET rating = :r, comment = :c, created_at = :t",
            m=msg_id,
            r=rating,
            c=comment,
            t=now,
        )

    async def purge_expired(self, now: datetime) -> int:
        """90-day retention: conversations past `retained_until` are deleted with their
        messages and feedback."""
        return await self._x("DELETE FROM assistant.conversations WHERE retained_until < :t", t=now)

    async def save_eval(self, row: dict[str, Any]) -> None:
        await self._x(
            "INSERT INTO assistant.eval_runs VALUES (:id, :run_at, :provider, :model, "
            ":suite, CAST(:metrics AS jsonb), :passed)",
            **{**row, "metrics": json.dumps(row["metrics"])},
        )

    # staff analytics ---------------------------------------------------------
    async def analytics(self, since: datetime) -> dict[str, Any]:
        daily = await self._q(
            """
            SELECT (c.started_at AT TIME ZONE 'Asia/Kolkata')::date AS day, count(*) AS n
            FROM assistant.conversations c WHERE c.started_at >= :t GROUP BY 1 ORDER BY 1""",
            t=since,
        )
        cats = await self._q(
            """
            SELECT coalesce(category, 'other') AS category, count(*) AS n FROM assistant.messages
            WHERE role = 'assistant' AND created_at >= :t GROUP BY 1 ORDER BY 2 DESC""",
            t=since,
        )
        tools = await self._q(
            """
            SELECT t->>'name' AS tool, count(*) AS n FROM assistant.messages,
              jsonb_array_elements(tool_calls) t
            WHERE role = 'assistant' AND created_at >= :t GROUP BY 1 ORDER BY 2 DESC""",
            t=since,
        )
        lat = await self._q(
            """
            SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50,
                   percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95,
                   count(*) AS turns
            FROM assistant.messages WHERE role = 'assistant' AND created_at >= :t""",
            t=since,
        )
        flags = await self._q(
            """
            SELECT k AS flag, count(*) AS n FROM assistant.messages,
              jsonb_object_keys(guardrail_flags) k
            WHERE created_at >= :t GROUP BY 1 ORDER BY 2 DESC""",
            t=since,
        )
        fb = await self._q(
            """
            SELECT count(*) FILTER (WHERE rating = 'UP') AS up,
                   count(*) FILTER (WHERE rating = 'DOWN') AS down
            FROM assistant.feedback WHERE created_at >= :t""",
            t=since,
        )
        evals = await self._q(
            "SELECT run_at, provider, model, suite, metrics, passed FROM "
            "assistant.eval_runs ORDER BY run_at DESC LIMIT 4"
        )
        up, down = int(fb[0]["up"]), int(fb[0]["down"])
        return {
            "conversations_per_day": daily,
            "question_categories": cats,
            "tool_usage": tools,
            "latency_ms": {"p50": lat[0]["p50"], "p95": lat[0]["p95"]},
            "turns": int(lat[0]["turns"]),
            "guardrail_triggers": flags,
            "thumbs_up_rate": round(up / (up + down), 3) if up + down else None,
            "feedback": {"up": up, "down": down},
            "latest_evals": evals,
        }

    async def review(self, rating: str | None, limit: int = 50) -> list[dict[str, Any]]:
        """Masked conversation review: redacted content only, no customer identifiers."""
        return await self._q(
            """
            SELECT m.id, m.conversation_id, m.content_redacted, m.tool_calls, m.guardrail_flags,
                   m.latency_ms, m.category, m.created_at, f.rating, f.comment,
                   (SELECT u.content_redacted FROM assistant.messages u
                    WHERE u.conversation_id = m.conversation_id AND u.role = 'user'
                      AND u.created_at <= m.created_at ORDER BY u.created_at DESC LIMIT 1)
                    AS question
            FROM assistant.messages m LEFT JOIN assistant.feedback f ON f.message_id = m.id
            WHERE m.role = 'assistant' AND (CAST(:r AS text) IS NULL OR f.rating = :r)
            ORDER BY m.created_at DESC LIMIT :n""",
            r=rating,
            n=limit,
        )
