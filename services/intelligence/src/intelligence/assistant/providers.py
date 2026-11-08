"""LLM providers (SPEC 17): `stream_chat(system, messages, tools)` → TextDelta / ToolCall / Done.

Messages use Anthropic-style blocks internally:
  {"role": "user"|"assistant", "content": str | [{"type": "text"|"tool_use"|"tool_result", …}]}
`Done.assistant_content` carries the provider's raw assistant blocks so the orchestrator can
append them unchanged within a turn (required for thinking blocks on current Claude models).
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

import httpx

Message = dict[str, Any]
Tool = dict[str, Any]


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass
class Done:
    stop_reason: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    assistant_content: list[dict[str, Any]] = field(default_factory=list)


Event = TextDelta | ToolCall | Done


class LLMProvider(Protocol):
    name: str
    model: str

    def stream_chat(
        self, system: str, messages: list[Message], tools: list[Tool], max_tokens: int = 2048
    ) -> AsyncIterator[Event]: ...


# --------------------------------------------------------------------------- Anthropic
class AnthropicProvider:
    """Claude via the official SDK. Chat answers are short and latency-sensitive, so effort is
    `low`; refusals are retried server-side on Anthropic's recommended fallback model."""

    name = "anthropic"

    def __init__(
        self, api_key: str, model: str = "claude-opus-5-5", base_url: str = "", effort: str = "low"
    ) -> None:
        import anthropic

        kwargs: dict[str, Any] = {"api_key": api_key or None, "timeout": 20.0, "max_retries": 1}
        if base_url:
            kwargs["base_url"] = base_url
        self._client = anthropic.AsyncAnthropic(**kwargs)
        self.model = model
        self._effort = effort

    async def stream_chat(
        self, system: str, messages: list[Message], tools: list[Tool], max_tokens: int = 2048
    ) -> AsyncIterator[Event]:
        api_tools = [{**t, "strict": True, "eager_input_streaming": True} for t in tools]
        async with self._client.beta.messages.stream(
            model=self.model,
            max_tokens=max_tokens,
            system=system,
            # Internal blocks already use the Messages API shape; cast at the boundary.
            messages=cast(Any, messages),
            tools=cast(Any, api_tools),
            output_config=cast(Any, {"effort": self._effort}),
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            async for event in stream:
                if event.type == "text":
                    yield TextDelta(event.text)
            final = await stream.get_final_message()
        content = [b.model_dump(exclude_none=True) for b in final.content]
        if final.stop_reason == "tool_use":
            for b in final.content:
                if b.type == "tool_use":
                    yield ToolCall(b.id, b.name, dict(b.input) if isinstance(b.input, dict) else {})
        yield Done(
            str(final.stop_reason),
            str(final.model),
            final.usage.input_tokens,
            final.usage.output_tokens,
            content,
        )


# --------------------------------------------------------------------------- OpenAI-compatible
class OpenAICompatibleProvider:
    """Any `/chat/completions` endpoint with function calling (OpenAI-compatible servers,
    Ollama). Non-streaming request; the orchestrator streams the checked answer itself."""

    name = "openai-compatible"
    MAX_ATTEMPTS = 4
    RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
    MAX_WAIT_S = 20.0

    def __init__(
        self, base_url: str, model: str, api_key: str = "", client: httpx.AsyncClient | None = None
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self.model = model
        self._key = api_key
        self._http = client or httpx.AsyncClient(timeout=60.0)

    @staticmethod
    def _convert(system: str, messages: list[Message]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for m in messages:
            if isinstance(m["content"], str):
                out.append({"role": m["role"], "content": m["content"]})
                continue
            texts = [b["text"] for b in m["content"] if b["type"] == "text"]
            calls = [b for b in m["content"] if b["type"] == "tool_use"]
            results = [b for b in m["content"] if b["type"] == "tool_result"]
            if m["role"] == "assistant":
                msg: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts) or None}
                if calls:
                    # Gemini 3 (via its OpenAI-compatible API) returns a thought signature with
                    # each function call and rejects the next request unless it is sent back.
                    msg["tool_calls"] = [
                        {
                            "id": c["id"],
                            "type": "function",
                            "function": {"name": c["name"], "arguments": json.dumps(c["input"])},
                            **(
                                {"extra_content": c["extra_content"]}
                                if c.get("extra_content")
                                else {}
                            ),
                        }
                        for c in calls
                    ]
                out.append(msg)
            else:
                out.extend(
                    {"role": "tool", "tool_call_id": r["tool_use_id"], "content": r["content"]}
                    for r in results
                )
                if texts:
                    out.append({"role": "user", "content": "\n".join(texts)})
        return out

    async def _post_with_retry(
        self, body: dict[str, Any], headers: dict[str, str]
    ) -> httpx.Response:
        """POST, retrying rate limits (429) and brief provider outages (5xx) a few times.

        Free-tier hosted models rate-limit bursts; waiting a moment is better than telling a
        customer the assistant is unavailable. Honours Retry-After (capped), else backs off.
        """
        for attempt in range(1, self.MAX_ATTEMPTS + 1):
            r = await self._http.post(self._url, json=body, headers=headers)
            # A daily quota does not clear in seconds, so retrying would only burn the demo's time.
            daily = r.status_code == 429 and "PerDay" in r.text
            if r.status_code not in self.RETRY_STATUS or daily or attempt == self.MAX_ATTEMPTS:
                r.raise_for_status()
                return r
            try:
                wait = float(r.headers.get("retry-after", ""))
            except ValueError:
                wait = 2.0 * attempt
            await asyncio.sleep(min(wait, self.MAX_WAIT_S))
        raise AssertionError("unreachable")  # pragma: no cover

    async def stream_chat(
        self, system: str, messages: list[Message], tools: list[Tool], max_tokens: int = 2048
    ) -> AsyncIterator[Event]:
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": self._convert(system, messages),
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["input_schema"],
                    },
                }
                for t in tools
            ],
        }
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        r = await self._post_with_retry(body, headers)
        data = r.json()
        choice = data["choices"][0]
        msg = choice["message"]
        content: list[dict[str, Any]] = []
        if msg.get("content"):
            content.append({"type": "text", "text": msg["content"]})
            yield TextDelta(msg["content"])
        for c in msg.get("tool_calls") or []:
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {"__invalid__": True}
            block: dict[str, Any] = {
                "type": "tool_use",
                "id": c["id"],
                "name": c["function"]["name"],
                "input": args,
            }
            if c.get("extra_content"):
                block["extra_content"] = c["extra_content"]
            content.append(block)
            yield ToolCall(c["id"], c["function"]["name"], args)
        usage = data.get("usage") or {}
        yield Done(
            "tool_use" if msg.get("tool_calls") else "end_turn",
            self.model,
            int(usage.get("prompt_tokens", 0)),
            int(usage.get("completion_tokens", 0)),
            content,
        )


# --------------------------------------------------------------------------- Fake (tests / CI)
_MONTHS = {
    m: i
    for i, m in enumerate(
        [
            "january",
            "february",
            "march",
            "april",
            "may",
            "june",
            "july",
            "august",
            "september",
            "october",
            "november",
            "december",
        ],
        start=1,
    )
}
_CATEGORY_WORDS = {
    "food": ["Dining", "Groceries"],
    "dining": ["Dining"],
    "restaurant": ["Dining"],
    "eating out": ["Dining"],
    "grocer": ["Groceries"],
    "travel": ["Travel"],
    "fuel": ["Fuel"],
    "petrol": ["Fuel"],
    "shopping": ["Shopping"],
    "rent": ["Rent"],
    "utilit": ["Utilities"],
    "bill": ["Utilities"],
    "entertainment": ["Entertainment"],
    "health": ["Health"],
    "medical": ["Health"],
    "education": ["Education"],
    "emi": ["EMI"],
}


def _period(q: str) -> str:
    q = q.lower()
    for name, num in _MONTHS.items():
        if name in q:
            return f"month:{num:02d}"
    if "this month" in q:
        return "this_month"
    if "last 3 months" in q or "three months" in q or "quarter" in q:
        return "last_3_months"
    return "last_month"


def _amount_inr(q: str) -> int | None:
    m = re.search(r"(?:₹|rs\.?\s*|inr\s*)?(\d+(?:\.\d+)?)\s*(lakh|lac|l\b|crore|k)?", q, re.I)
    if not m:
        return None
    v = float(m.group(1))
    unit = (m.group(2) or "").lower()
    v *= {"lakh": 1e5, "lac": 1e5, "l": 1e5, "crore": 1e7, "k": 1e3}.get(unit, 1)
    return int(v)


class FakeProvider:
    """Deterministic stand-in for an LLM: keyword routing to tools, then an answer assembled
    only from the tools' `summary` fields. Used by tests and the CI eval run."""

    name = "fake"
    model = "fake-assistant-v1"

    def __init__(self, ungrounded_once: bool = False) -> None:
        self._ungrounded_once = ungrounded_once  # test hook for the grounding retry

    def plan(self, q: str) -> list[tuple[str, dict[str, Any]]]:
        ql = q.lower()

        def has(*words: str) -> bool:
            return any(re.search(rf"\b{re.escape(w)}\b", ql) for w in words)

        cats = sorted({c for w, cs in _CATEGORY_WORDS.items() if w in ql for c in cs})
        if re.match(
            r"^(how (do|can|does|is|are)|explain|what (is|are) (a|an|the) "
            r"(cooling|daily|fees?|limits?|risk|emi|otp))\b",
            ql,
        ):
            return [("search_knowledge_base", {"query": q[:200]})]
        if has("held", "blocked", "on hold", "alert", "alerts", "was this you", "pending") or (
            has("status") and has("transfer", "transfers", "payment", "payments")
        ):
            return [("get_fraud_alerts_and_transfer_status", {})]
        if has("afford", "affordable", "loan", "emi", "borrow") and _amount_inr(ql):
            return [
                (
                    "check_loan_affordability",
                    {
                        "amount_inr": _amount_inr(ql),
                        "tenure_months": int(m.group(1))
                        if (m := re.search(r"(\d+)\s*months?", ql))
                        else 36,
                        "product_id": "LN-HOME"
                        if has("home")
                        else "LN-CAR"
                        if has("car")
                        else "LN-PERSONAL",
                    },
                )
            ]
        if has("unusual", "suspicious", "strange", "odd", "anomaly", "anomalies"):
            return [("find_unusual_transactions", {})]
        if has("invest", "recommend", "suggest", "suggestions", "save more"):
            return [("get_recommendations", {})]
        if has("balance", "balances") or "how much money do i have" in ql:
            return [("get_accounts_and_balances", {})]
        if has("spend", "spent", "spending", "expense", "expenses", "expenditure"):
            args: dict[str, Any] = {"period": _period(ql)}
            if cats:
                args["categories"] = cats
            return [("spending_summary", args)]
        if has("transaction", "transactions", "paid", "purchases"):
            m = re.search(r"(?:at|to|from)\s+([a-z][a-z ]{2,30})\??$", ql)
            return [("search_transactions", {"text": m.group(1).strip()} if m else {})]
        if has(
            "fee",
            "fees",
            "limit",
            "limits",
            "otp",
            "payee",
            "freeze",
            "cooling",
            "scam",
            "privacy",
            "consent",
            "charges",
            "why",
            "what is",
            "what are",
        ):
            return [("search_knowledge_base", {"query": q[:200]})]
        return []

    async def stream_chat(
        self, system: str, messages: list[Message], tools: list[Tool], max_tokens: int = 2048
    ) -> AsyncIterator[Event]:
        last = messages[-1]
        content = last["content"]
        results = (
            [b for b in content if b.get("type") == "tool_result"]
            if isinstance(content, list)
            else []
        )
        if results:
            parts = []
            for r in results:
                m = re.search(r"<data[^>]*>\n(.*)\n</data>", r["content"], re.S)
                try:
                    payload = json.loads(m.group(1) if m else r["content"])
                    parts.append(str(payload.get("summary", "")))
                except (json.JSONDecodeError, AttributeError):
                    parts.append("I couldn't read that result.")
            text = "\n\n".join(p for p in parts if p) or "I couldn't find anything for that."
            if self._ungrounded_once:
                self._ungrounded_once = False
                text += "\n\nYou also earned ₹98,765.43 in interest."  # deliberately ungrounded
            yield TextDelta(text)
            yield Done(
                "end_turn",
                self.model,
                len(str(messages)) // 4,
                len(text) // 4,
                [{"type": "text", "text": text}],
            )
            return
        q = (
            content
            if isinstance(content, str)
            else " ".join(b.get("text", "") for b in content if b.get("type") == "text")
        )
        if "[regenerate]" in q or "Some numbers in your previous answer" in q:
            text = "I couldn't verify those figures."
            yield TextDelta(text)
            yield Done("end_turn", self.model, 0, 0, [{"type": "text", "text": text}])
            return
        plan = self.plan(q)
        if not plan:
            text = (
                "I can help with your Aurora Bank accounts, spending, alerts, transfers, "
                "products and how-to questions."
            )
            yield TextDelta(text)
            yield Done(
                "end_turn",
                self.model,
                len(q) // 4,
                len(text) // 4,
                [{"type": "text", "text": text}],
            )
            return
        blocks = []
        for i, (name, args) in enumerate(plan):
            call_id = f"call_{len(messages)}_{i}"
            blocks.append({"type": "tool_use", "id": call_id, "name": name, "input": args})
            yield ToolCall(call_id, name, args)
        yield Done("tool_use", self.model, len(q) // 4, 10, blocks)


class SpyProvider:
    """Wraps a provider and records every system prompt and message it is sent (UC08-AC4)."""

    def __init__(self, inner: LLMProvider) -> None:
        self.inner = inner
        self.name = f"spy:{inner.name}"
        self.model = inner.model
        self.seen: list[str] = []

    async def stream_chat(
        self, system: str, messages: list[Message], tools: list[Tool], max_tokens: int = 2048
    ) -> AsyncIterator[Event]:
        self.seen.append(json.dumps({"system": system, "messages": messages}, default=str))
        async for e in self.inner.stream_chat(system, messages, tools, max_tokens):
            yield e


def build_provider(
    kind: str, model: str, api_key: str, base_url: str, effort: str = "low"
) -> LLMProvider:
    if kind == "anthropic":
        return AnthropicProvider(api_key, model or "claude-opus-5-5", base_url, effort)
    if kind in ("openai", "openai-compatible", "openai_compatible", "ollama"):
        return OpenAICompatibleProvider(base_url or "http://localhost:11434/v1", model, api_key)
    return FakeProvider()
