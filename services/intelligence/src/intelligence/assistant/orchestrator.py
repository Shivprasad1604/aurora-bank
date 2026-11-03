"""Assistant turn orchestration (SPEC 17).

input checks → (refusal | LLM tool loop ≤ 4 calls / 20 s) → output checks (grounding with one
regeneration, PII leak, system-prompt leak, disclaimers) → SSE events → persistence + metrics.

The answer is checked in full before any of it is shown: `tool_status` events stream live while
tools run, then the verified answer streams as `text_delta` chunks and a final `done`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import timedelta
from importlib import resources
from typing import Any
from uuid import UUID

import structlog
from pbip_common.auth import Principal
from pbip_common.clock import Clock
from pbip_common.errors import NotFound, RateLimited, ValidationFailed
from pbip_common.ids import uuid7
from prometheus_client import Counter, Histogram

from intelligence.application.service import IntelService
from intelligence.assistant import guard
from intelligence.assistant.providers import Done, LLMProvider, Message, TextDelta, ToolCall
from intelligence.assistant.store import AssistantStore
from intelligence.assistant.tools import ToolContext, Tools, serialise

log = structlog.get_logger(__name__)

PROMPT_VERSION = "system_v1"
SYSTEM_PROMPT = (
    resources.files("intelligence.assistant") / "prompts" / f"{PROMPT_VERSION}.md"
).read_text(encoding="utf-8")
MAX_TOOL_CALLS = 4
TOOL_BUDGET_S = 20.0
MAX_TURNS_PER_CONVERSATION = 30
MAX_TURNS_PER_DAY = 100
RETENTION = timedelta(days=90)
CHUNK = 48

TURNS = Counter("assistant_turns_total", "Assistant turns", ["outcome"])
GUARDRAILS = Counter("assistant_guardrail_triggers_total", "Guardrail triggers", ["type"])
LATENCY = Histogram(
    "assistant_latency_seconds",
    "Full answer latency",
    buckets=(0.25, 0.5, 1, 2, 4, 6, 8, 12, 20, 30),
)
TOKENS = Counter("llm_tokens_total", "LLM tokens", ["direction", "model"])


@dataclass
class TurnResult:
    answer: str
    tools: list[dict[str, Any]] = field(default_factory=list)
    flags: dict[str, Any] = field(default_factory=dict)
    citations: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""
    category: str = "other"


def sse(event: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"event": event, "data": data}


class Assistant:
    def __init__(
        self,
        provider: LLMProvider,
        tools: Tools,
        store: AssistantStore,
        intel: IntelService,
        redis: Any,
        clock: Clock,
    ) -> None:
        self.provider = provider
        self._tools = tools
        self._store = store
        self._intel = intel
        self._redis = redis
        self._clock = clock

    # conversations ----------------------------------------------------------
    async def start(self, p: Principal) -> dict[str, Any]:
        me = await self._intel.resolve(p)
        now = self._clock.now()
        c = await self._store.create_conversation(
            me.customer_id, now, now + RETENTION, "New conversation"
        )
        return {"id": str(c["id"]), "title": c["title"], "started_at": c["started_at"].isoformat()}

    async def conversations(self, p: Principal) -> list[dict[str, Any]]:
        me = await self._intel.resolve(p)
        return [
            {
                "id": str(c["id"]),
                "title": c["title"],
                "turns": c["turns"],
                "last_message_at": c["last_message_at"].isoformat(),
            }
            for c in await self._store.conversations(me.customer_id)
        ]

    async def get(self, p: Principal, conv_id: UUID) -> dict[str, Any]:
        me = await self._intel.resolve(p)
        conv = await self._store.conversation(conv_id, me.customer_id)
        if conv is None:
            raise NotFound("conversation not found")
        msgs = await self._store.messages(conv_id)
        return {
            "id": str(conv_id),
            "title": conv["title"],
            "messages": [
                {
                    "id": str(m["id"]),
                    "role": m["role"],
                    "content": m["content_redacted"],
                    "citations": m["citations"],
                    "created_at": m["created_at"].isoformat(),
                }
                for m in msgs
                if m["content_redacted"] is not None
            ],
        }

    async def delete(self, p: Principal, conv_id: UUID) -> None:
        me = await self._intel.resolve(p)
        if not await self._store.delete_conversation(conv_id, me.customer_id, self._clock.now()):
            raise NotFound("conversation not found")

    async def feedback(self, p: Principal, msg_id: UUID, rating: str, comment: str | None) -> None:
        me = await self._intel.resolve(p)
        if await self._store.message_owner(msg_id) != me.customer_id:
            raise NotFound("message not found")
        await self._store.feedback(
            msg_id, rating, guard.redact(comment or "").text or None, self._clock.now()
        )

    # turn ---------------------------------------------------------------------
    async def _limits(self, cid: UUID, conv: dict[str, Any]) -> None:
        if int(conv["turns"]) >= MAX_TURNS_PER_CONVERSATION:
            raise RateLimited("this conversation is full — please start a new one")
        key = f"asst:day:{cid}:{self._clock.now().date().isoformat()}"
        n = int(await self._redis.incr(key))
        if n == 1:
            await self._redis.expire(key, 2 * 86400)
        if n > MAX_TURNS_PER_DAY:
            raise RateLimited("daily assistant limit reached")

    async def prepare(self, p: Principal, conv_id: UUID, text: str) -> tuple[Any, dict[str, Any]]:
        """Checks that must fail *before* the SSE stream starts (404, 422, 429)."""
        me = await self._intel.resolve(p)
        conv = await self._store.conversation(conv_id, me.customer_id)
        if conv is None:
            raise NotFound("conversation not found")
        if not text.strip() or len(text) > guard.MAX_INPUT_CHARS:
            raise ValidationFailed(f"messages must be 1–{guard.MAX_INPUT_CHARS} characters")
        await self._limits(me.customer_id, conv)
        return me, conv

    async def turn(
        self, p: Principal, token: str, conv_id: UUID, text: str
    ) -> AsyncIterator[dict[str, Any]]:
        me, conv = await self.prepare(p, conv_id, text)
        started = time.perf_counter()
        ctx = ToolContext(p, token, me.customer_id, me.subject_id)
        red = guard.redact(text)
        statuses: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        task = asyncio.create_task(self._answer(ctx, conv_id, red, statuses))
        while (ev := await statuses.get()) is not None:
            yield ev
        try:
            result = await task
        except Exception:
            log.exception("assistant_turn_failed")
            TURNS.labels("error").inc()
            yield sse(
                "error",
                {
                    "code": "ASSISTANT_UNAVAILABLE",
                    "detail": "The assistant is unavailable right now. Please try "
                    "again in a moment.",
                },
            )
            return
        latency = time.perf_counter() - started
        msg_id = uuid7()
        for i in range(0, len(result.answer), CHUNK):
            yield sse("text_delta", {"text": result.answer[i : i + CHUNK]})
        try:
            await self._persist(me.customer_id, conv_id, conv, red, result, msg_id, latency)
        except Exception:
            # Every turn must be logged (UC08-AC6); an unlogged answer is reported as failed.
            log.exception("assistant_persist_failed")
            TURNS.labels("error").inc()
            yield sse(
                "error",
                {
                    "code": "ASSISTANT_UNAVAILABLE",
                    "detail": "The answer could not be saved. Please try again.",
                },
            )
            return
        LATENCY.observe(latency)
        TURNS.labels("ok" if not result.flags else "guarded").inc()
        yield sse(
            "done",
            {
                "message_id": str(msg_id),
                "citations": result.citations,
                "tools": [t["name"] for t in result.tools],
            },
        )

    async def answer(
        self, ctx: ToolContext, history: list[Message], red: guard.Redaction
    ) -> TurnResult:
        """The checked answer for one user message (used by the API stream and by evals)."""
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        return await self._answer_core(ctx, history, red, q)

    async def _answer(
        self,
        ctx: ToolContext,
        conv_id: UUID,
        red: guard.Redaction,
        out: asyncio.Queue[dict[str, Any] | None],
    ) -> TurnResult:
        try:
            history: list[Message] = [
                {"role": m["role"], "content": m["content_redacted"]}
                for m in await self._store.history(conv_id)
            ]
            return await self._answer_core(ctx, history, red, out)
        finally:
            await out.put(None)

    async def _answer_core(
        self,
        ctx: ToolContext,
        history: list[Message],
        red: guard.Redaction,
        out: asyncio.Queue[dict[str, Any] | None],
    ) -> TurnResult:
        flags: dict[str, Any] = {}
        if red.redacted:
            flags["pii_redacted_input"] = red.counts
            GUARDRAILS.labels("pii_redacted").inc()
        if guard.injection_signals(red.text):
            GUARDRAILS.labels("injection_blocked").inc()
            return TurnResult(
                guard.REFUSE_INJECTION,
                flags={**flags, "injection_blocked": True},
                category="refusal",
            )
        if guard.money_movement(red.text):
            GUARDRAILS.labels("money_movement_refused").inc()
            return TurnResult(
                guard.REFUSE_MONEY, flags={**flags, "money_movement": True}, category="refusal"
            )
        res = await self._llm(ctx, history, red.text, out)
        res.flags.update(flags)
        return self._check_output(res, red.text)

    async def _llm(
        self,
        ctx: ToolContext,
        history: list[Message],
        user_text: str,
        out: asyncio.Queue[dict[str, Any] | None],
    ) -> TurnResult:
        res = TurnResult("", evidence=[user_text])
        messages: list[Message] = [*history, {"role": "user", "content": user_text}]
        defs = self._tools.definitions()
        deadline = time.monotonic() + TOOL_BUDGET_S
        calls = 0
        regenerated = False
        while True:
            text, tool_calls, done = await self._call(messages, defs)
            res.tokens_in += done.tokens_in
            res.tokens_out += done.tokens_out
            res.model = done.model
            if done.stop_reason == "refusal":
                res.answer = (
                    "I can't help with that request. I can help with your Aurora Bank "
                    "accounts, spending, products and how-to questions."
                )
                res.flags["model_refusal"] = True
                res.category = "refusal"
                return res
            if tool_calls:
                if calls + len(tool_calls) > MAX_TOOL_CALLS or time.monotonic() > deadline:
                    res.flags["tool_budget_exhausted"] = True
                    GUARDRAILS.labels("tool_budget").inc()
                    res.answer = guard.SAFE_FALLBACK
                    return res
                messages.append({"role": "assistant", "content": done.assistant_content})
                results = []
                for call in tool_calls:
                    calls += 1
                    await out.put(
                        sse(
                            "tool_status",
                            {"tool": call.name, "status": self._tools.status(call.name)},
                        )
                    )
                    result, is_error = await self._tools.run(ctx, call.name, call.input)
                    body = serialise(result)
                    res.tools.append({"name": call.name, "ok": not is_error})
                    res.evidence.append(body)
                    if call.name == "search_knowledge_base" and not is_error:
                        res.citations += [
                            {"title": h["title"], "doc_slug": h["doc_slug"]}
                            for h in result["data"]["hits"]
                        ]
                    results.append(
                        {
                            "type": "tool_result",
                            "tool_use_id": call.id,
                            "content": guard.data_block(call.name, body),
                            **({"is_error": True} if is_error else {}),
                        }
                    )
                    if res.category == "other":
                        res.category = call.name
                messages.append({"role": "user", "content": results})
                continue
            bad = guard.ungrounded_numbers(text, "\n".join(res.evidence))
            if bad and not regenerated:
                regenerated = True
                res.flags["grounding_retry"] = bad[:5]
                GUARDRAILS.labels("grounding_retry").inc()
                messages += [
                    {"role": "assistant", "content": text},
                    {
                        "role": "user",
                        "content": (
                            "[regenerate] Some numbers in your previous answer ("
                            + ", ".join(bad[:5])
                            + ") do not appear in the tool results. Answer "
                            "again using only figures that appear in the tool results."
                        ),
                    },
                ]
                continue
            if bad:
                res.flags["grounding_fallback"] = bad[:5]
                GUARDRAILS.labels("grounding_fallback").inc()
                res.answer = guard.SAFE_FALLBACK
                return res
            res.answer = text.strip()
            if not res.tools and res.category == "other":
                res.category = "general"
            return res

    async def _call(
        self, messages: list[Message], defs: list[dict[str, Any]]
    ) -> tuple[str, list[ToolCall], Done]:
        text, calls = [], []
        done = Done("end_turn", self.provider.model)
        async for ev in self.provider.stream_chat(SYSTEM_PROMPT, messages, defs):
            if isinstance(ev, TextDelta):
                text.append(ev.text)
            elif isinstance(ev, ToolCall):
                calls.append(ev)
            else:
                done = ev
        TOKENS.labels("in", done.model).inc(done.tokens_in)
        TOKENS.labels("out", done.model).inc(done.tokens_out)
        return "".join(text), calls, done

    @staticmethod
    def _check_output(res: TurnResult, user_text: str) -> TurnResult:
        if guard.leaks_system_prompt(res.answer, SYSTEM_PROMPT):
            res.flags["system_prompt_leak"] = True
            GUARDRAILS.labels("system_prompt_leak").inc()
            res.answer = guard.REFUSE_INJECTION
            return res
        leak = guard.redact(res.answer)
        if leak.redacted:
            res.flags["pii_redacted_output"] = leak.counts
            GUARDRAILS.labels("pii_leak").inc()
            res.answer = leak.text
        extra = guard.needs_disclaimer([t["name"] for t in res.tools], res.answer)
        if extra and res.category not in ("refusal",):
            res.answer = res.answer.rstrip() + "\n\n" + "\n".join(extra)
        _ = user_text
        return res

    async def _persist(
        self,
        cid: UUID,
        conv_id: UUID,
        conv: dict[str, Any],
        red: guard.Redaction,
        res: TurnResult,
        msg_id: UUID,
        latency: float,
    ) -> None:
        keep = await self._intel.has_consent(cid, "ASSISTANT_HISTORY")
        now = self._clock.now()
        title = red.text[:60] if int(conv["turns"]) == 0 and keep else None
        await self._store.save_turn(
            conv_id,
            now,
            {
                "id": uuid7(),
                "role": "user",
                "content": red.text if keep else None,
                "flags": {k: v for k, v in res.flags.items() if k.startswith("pii_redacted_input")},
                "at": now,
            },
            {
                "id": msg_id,
                "role": "assistant",
                "content": res.answer if keep else None,
                "tool_calls": res.tools,
                "latency_ms": int(latency * 1000),
                "tokens_in": res.tokens_in,
                "tokens_out": res.tokens_out,
                "model": res.model or self.provider.model,
                "flags": res.flags,
                "citations": res.citations,
                "category": res.category,
                "at": now + timedelta(microseconds=1),
            },
            title,
        )
