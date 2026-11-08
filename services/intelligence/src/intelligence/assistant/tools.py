"""The assistant's 8 read-only tools (SPEC 17).

Identity comes only from `ToolContext` (built from the session principal). No schema accepts a
customer or account id, every schema forbids extra properties, and arguments are re-validated
here — a model cannot widen the scope. Each tool returns `{"summary": …, "data": …}`; the
summary is a customer-safe sentence built from the data, and free text that came from outside
(transaction references, merchant names) is screened for embedded instructions.
"""

from __future__ import annotations

import json
import statistics
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pbip_common.auth import Principal
from pbip_common.clock import Clock
from pbip_common.errors import DomainError
from pbip_common.money import Money
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from intelligence.application.service import IntelService
from intelligence.assistant.core_client import CoreReader, CoreUnavailable
from intelligence.assistant.guard import injection_signals, redact, strip_links
from intelligence.assistant.kb import KnowledgeBase
from intelligence.infrastructure.repo import IntelStore

IST = ZoneInfo("Asia/Kolkata")
MAX_ROWS = 50
CATEGORIES = [
    "Groceries",
    "Dining",
    "Shopping",
    "Travel",
    "Fuel",
    "Utilities",
    "Rent",
    "EMI",
    "Insurance",
    "Investments",
    "Entertainment",
    "Health",
    "Education",
    "Transfers",
    "Salary",
    "Interest",
    "Refunds",
    "Cash",
    "Other",
]


def inr(minor: int) -> str:
    return Money(int(minor), "INR").format_en_in()


def safe_text(s: str | None, limit: int = 60) -> str:
    """Outside text (references, merchants) is data: drop instruction-like content and PII."""
    if not s:
        return ""
    if injection_signals(s):
        return "[text removed]"
    return strip_links(redact(s[:limit]).text)


@dataclass(frozen=True)
class ToolContext:
    principal: Principal
    token: str
    customer_id: UUID
    subject_id: str


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class SearchArgs(_Args):
    text: str | None = Field(default=None, max_length=64)
    category: Literal[tuple(CATEGORIES)] | None = None  # type: ignore[valid-type]
    direction: Literal["DR", "CR"] | None = None
    date_from: date | None = None
    date_to: date | None = None
    min_amount_inr: int | None = Field(default=None, ge=0, le=10**9)
    max_amount_inr: int | None = Field(default=None, ge=0, le=10**9)


class SpendingArgs(_Args):
    period: str = Field(
        default="last_month",
        pattern=r"^(this_month|last_month|last_3_months|"
        r"month:(0[1-9]|1[0-2])|\d{4}-(0[1-9]|1[0-2]))$",
    )
    categories: list[Literal[tuple(CATEGORIES)]] | None = Field(  # type: ignore[valid-type]
        default=None, max_length=8
    )
    group_by: Literal["category", "merchant", "month"] = "category"


class UnusualArgs(_Args):
    days: int = Field(default=30, ge=7, le=90)


class LoanArgs(_Args):
    amount_inr: int = Field(ge=1000, le=10**8)
    tenure_months: int = Field(default=36, ge=6, le=360)
    product_id: Literal["LN-PERSONAL", "LN-HOME", "LN-CAR", "LN-EDU"] = "LN-PERSONAL"


class KbArgs(_Args):
    query: str = Field(min_length=2, max_length=300)


def _schema(model: type[BaseModel]) -> dict[str, Any]:
    s = model.model_json_schema()
    s.pop("title", None)
    for p in s.get("properties", {}).values():
        p.pop("title", None)
    s["additionalProperties"] = False
    s.setdefault("properties", {})
    s.setdefault("required", [])
    return s


Handler = Callable[[ToolContext, Any], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[_Args]
    status: str  # customer-facing chip text


class Tools:
    def __init__(
        self,
        core: CoreReader,
        intel: IntelService,
        store: IntelStore,
        kb: KnowledgeBase,
        clock: Clock,
    ) -> None:
        self._core = core
        self._intel = intel
        self._store = store
        self._kb = kb
        self._clock = clock
        entries: list[tuple[ToolSpec, Handler]] = [
            (
                ToolSpec(
                    "get_accounts_and_balances",
                    "The customer's accounts with available and ledger balances.",
                    NoArgs,
                    "Checking your balances…",
                ),
                self.accounts,
            ),
            (
                ToolSpec(
                    "search_transactions",
                    "Search the customer's transactions (≤ 50 rows, summarised) by text, "
                    "category, direction (DR debit / CR credit), dates (YYYY-MM-DD) or "
                    "amount range in whole rupees.",
                    SearchArgs,
                    "Checking your transactions…",
                ),
                self.search,
            ),
            (
                ToolSpec(
                    "spending_summary",
                    "Totals of the customer's spending for a period: this_month, "
                    "last_month, last_3_months, month:MM (most recent such month) or "
                    "YYYY-MM; optionally only some categories; grouped by category, "
                    "merchant or month.",
                    SpendingArgs,
                    "Adding up your spending…",
                ),
                self.spending,
            ),
            (
                ToolSpec(
                    "find_unusual_transactions",
                    "Debits that are unusually large for the customer's own history in "
                    "that category, plus fraud-engine alerts, over the last N days.",
                    UnusualArgs,
                    "Looking for unusual activity…",
                ),
                self.unusual,
            ),
            (
                ToolSpec(
                    "get_recommendations",
                    "The customer's current product recommendations with reasons.",
                    NoArgs,
                    "Fetching your recommendations…",
                ),
                self.recommendations,
            ),
            (
                ToolSpec(
                    "check_loan_affordability",
                    "EMI, FOIR, eligibility and maximum amount for a loan of amount_inr "
                    "(whole rupees) over tenure_months for a loan product.",
                    LoanArgs,
                    "Checking loan affordability…",
                ),
                self.loan,
            ),
            (
                ToolSpec(
                    "get_fraud_alerts_and_transfer_status",
                    "The customer's fraud alerts with customer-safe explanations and the "
                    "status of recent transfers (including held or blocked ones).",
                    NoArgs,
                    "Checking alerts and transfers…",
                ),
                self.alerts,
            ),
            (
                ToolSpec(
                    "search_knowledge_base",
                    "Aurora Bank help articles: how-to, fees, limits, security, products.",
                    KbArgs,
                    "Searching help articles…",
                ),
                self.knowledge,
            ),
        ]
        self.specs: dict[str, tuple[ToolSpec, Handler]] = {s.name: (s, h) for s, h in entries}

    def definitions(self) -> list[dict[str, Any]]:
        return [
            {"name": s.name, "description": s.description, "input_schema": _schema(s.args)}
            for s, _ in self.specs.values()
        ]

    def status(self, name: str) -> str:
        return self.specs[name][0].status if name in self.specs else "Working…"

    async def run(
        self, ctx: ToolContext, name: str, raw: dict[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        """Returns (result, is_error). Unknown tools and invalid arguments are errors the model
        sees; they never reach a handler."""
        if name not in self.specs:
            return {"error": f"unknown tool {name}"}, True
        spec, handler = self.specs[name]
        try:
            args = spec.args.model_validate(raw)
        except ValidationError as exc:
            return {
                "error": "invalid arguments",
                "details": exc.errors(
                    include_url=False, include_context=False, include_input=False
                ),
            }, True
        try:
            return await handler(ctx, args), False
        except CoreUnavailable:
            return {"error": "account service temporarily unavailable"}, True
        except DomainError as exc:
            return {"error": exc.detail or exc.code}, True

    # ---------------------------------------------------------------- tools
    async def accounts(self, ctx: ToolContext, _: NoArgs) -> dict[str, Any]:
        accts = await self._core.accounts(ctx.token)
        rows = [
            {
                "name": a.get("nickname") or a["type"].title(),
                "last4": a["last4"],
                "available": inr(a["available_balance"]["amount_minor"]),
                "ledger": inr(a["ledger_balance"]["amount_minor"]),
                "status": a["status"],
            }
            for a in accts
        ]
        total = sum(int(a["available_balance"]["amount_minor"]) for a in accts)
        lines = [f"{r['name']} (••{r['last4']}): available {r['available']}" for r in rows]
        summary = (
            f"You have {len(rows)} account{'s' if len(rows) != 1 else ''}; total "
            f"available balance {inr(total)}.\n" + "\n".join(f"- {ln}" for ln in lines)
        )
        return {"summary": summary, "data": {"accounts": rows, "total_available": inr(total)}}

    async def search(self, ctx: ToolContext, a: SearchArgs) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": MAX_ROWS}
        if a.text:
            params["q"] = a.text
        if a.category:
            params["category"] = a.category
        if a.direction:
            params["direction"] = a.direction
        if a.date_from:
            params["from"] = a.date_from.isoformat()
        if a.date_to:
            params["to"] = a.date_to.isoformat()
        if a.min_amount_inr is not None:
            params["min_amount_minor"] = a.min_amount_inr * 100
        if a.max_amount_inr is not None:
            params["max_amount_minor"] = a.max_amount_inr * 100
        rows: list[dict[str, Any]] = []
        for acct in await self._core.accounts(ctx.token):
            rows += await self._core.transactions(ctx.token, acct["id"], params)
        rows.sort(key=lambda r: r["posted_at"], reverse=True)
        rows = rows[:MAX_ROWS]
        total = sum(int(r["amount"]["amount_minor"]) for r in rows if r["direction"] == "DR")
        items = [
            {
                "date": datetime.fromisoformat(r["posted_at"]).astimezone(IST).date().isoformat(),
                "description": safe_text(r.get("description")),
                "category": r["category"],
                "direction": r["direction"],
                "amount": inr(r["amount"]["amount_minor"]),
            }
            for r in rows
        ]
        top = "\n".join(
            f"- {i['date']} {i['description']} ({i['category']}): "
            f"{'−' if i['direction'] == 'DR' else '+'}{i['amount']}"
            for i in items[:10]
        )
        summary = (
            f"Found {len(items)} transaction{'s' if len(items) != 1 else ''}"
            + (f"; debits total {inr(total)}" if total else "")
            + "."
            + (f"\n{top}" if top else "")
        )
        return {
            "summary": summary,
            "data": {"count": len(items), "debit_total": inr(total), "transactions": items},
        }

    def _period(self, p: str) -> tuple[date, date, str]:
        today = self._clock.now().astimezone(IST).date()
        first = today.replace(day=1)
        if p == "this_month":
            return first, today + timedelta(days=1), first.strftime("%B %Y")
        if p == "last_3_months":
            start = (first - timedelta(days=1)).replace(day=1)
            start = (start - timedelta(days=1)).replace(day=1)
            start = (start - timedelta(days=1)).replace(day=1)
            return (
                start,
                first,
                f"{start.strftime('%B')}–{(first - timedelta(days=1)).strftime('%B %Y')}",
            )
        if p.startswith("month:"):
            m = int(p[6:])
            y = today.year if m < today.month else today.year - 1
            start = date(y, m, 1)
        elif p == "last_month":
            start = (first - timedelta(days=1)).replace(day=1)
        else:
            start = date(int(p[:4]), int(p[5:7]), 1)
        end = (start + timedelta(days=32)).replace(day=1)
        return start, end, start.strftime("%B %Y")

    async def spending(self, ctx: ToolContext, a: SpendingArgs) -> dict[str, Any]:
        start, end, label = self._period(a.period)
        key = {
            "category": "category",
            "merchant": "coalesce(merchant, category)",
            "month": "to_char(occurred_at AT TIME ZONE 'Asia/Kolkata', 'YYYY-MM')",
        }[a.group_by]
        cats = list(a.categories or [])
        async with self._store.unit() as tx:
            rows = await tx.q(
                f"SELECT {key} AS k, sum(amount_minor)::bigint AS total, count(*) AS n "  # noqa: S608  # nosec B608 (identifiers from code, values bound)
                "FROM intel.txn_facts WHERE customer_id = :c AND direction = 'DR' "
                "AND category NOT IN ('Transfers', 'Investments') "
                "AND (occurred_at AT TIME ZONE 'Asia/Kolkata')::date >= :a "
                "AND (occurred_at AT TIME ZONE 'Asia/Kolkata')::date < :b "
                "AND (cardinality(CAST(:cats AS text[])) = 0 "
                "OR category = ANY(CAST(:cats AS text[]))) "
                "GROUP BY 1 ORDER BY 2 DESC",
                c=ctx.customer_id,
                a=start,
                b=end,
                cats=cats,
            )
        total = sum(int(r["total"]) for r in rows)
        what = " and ".join(cats).lower() if cats else "spending"
        lines = "\n".join(f"- {safe_text(str(r['k']))}: {inr(int(r['total']))}" for r in rows[:8])
        summary = (
            f"Your {what} in {label} was {inr(total)}"
            + (f" across {sum(int(r['n']) for r in rows)} payments." if rows else ".")
            + (f"\n{lines}" if lines and (len(rows) > 1 or not cats) else "")
        )
        return {
            "summary": summary,
            "data": {
                "period": label,
                "from": start.isoformat(),
                "to_exclusive": end.isoformat(),
                "total": inr(total),
                "total_minor": total,
                "groups": [
                    {
                        "key": safe_text(str(r["k"])),
                        "total": inr(int(r["total"])),
                        "count": int(r["n"]),
                    }
                    for r in rows
                ],
            },
        }

    async def unusual(self, ctx: ToolContext, a: UnusualArgs) -> dict[str, Any]:
        now = self._clock.now()
        since = now - timedelta(days=a.days)
        async with self._store.unit() as tx:
            hist = await tx.q(
                "SELECT category, amount_minor FROM intel.txn_facts WHERE customer_id = :c "
                "AND direction = 'DR' AND occurred_at < :s AND occurred_at >= :h "
                "AND category NOT IN ('Transfers', 'Investments', 'Rent', 'EMI')",
                c=ctx.customer_id,
                s=since,
                h=since - timedelta(days=180),
            )
            recent = await tx.q(
                "SELECT occurred_at, category, merchant, amount_minor FROM intel.txn_facts "
                "WHERE customer_id = :c AND direction = 'DR' AND occurred_at >= :s "
                "AND category NOT IN ('Transfers', 'Investments', 'Rent', 'EMI') "
                "ORDER BY occurred_at DESC",
                c=ctx.customer_id,
                s=since,
            )
        by_cat: dict[str, list[int]] = {}
        for r in hist:
            by_cat.setdefault(r["category"], []).append(int(r["amount_minor"]))
        flagged = []
        for r in recent:
            past = by_cat.get(r["category"], [])
            amt = int(r["amount_minor"])
            if len(past) >= 5:
                mu, sd = statistics.mean(past), statistics.pstdev(past) or 1.0
                z = (amt - mu) / sd
                if z >= 3 and amt >= 2_000_00:
                    flagged.append(
                        {
                            "date": r["occurred_at"].astimezone(IST).date().isoformat(),
                            "merchant": safe_text(r["merchant"]) or r["category"],
                            "category": r["category"],
                            "amount": inr(amt),
                            "typical": inr(int(statistics.median(past))),
                            "z": round(z, 1),
                        }
                    )
        flagged.sort(key=lambda f: -float(str(f["z"])))
        try:
            alerts = await self._core.alerts(ctx.token)
        except CoreUnavailable:
            alerts = []
        open_alerts = [
            {
                "status": x["status"],
                "amount": inr(x["amount"]["amount_minor"]),
                "reasons": [safe_text(t, 120) for t in x["reasons"] if t],
            }
            for x in alerts
            if x["status"] not in ("RESOLVED", "CLOSED")
        ][:5]
        lines = [
            f"- {f['date']} {f['merchant']} ({f['category']}): {f['amount']} — your typical "
            f"{f['category'].lower()} payment is {f['typical']}"
            for f in flagged[:5]
        ]
        lines += [
            f"- Fraud alert ({x['status'].lower()}) for {x['amount']}: "
            f"{'; '.join(x['reasons'][:2])}"
            for x in open_alerts
        ]
        summary = (
            f"I found {len(flagged)} unusual expense{'s' if len(flagged) != 1 else ''} "
            f"in the last {a.days} days"
            + (
                f" and {len(open_alerts)} open fraud alert{'s' if len(open_alerts) != 1 else ''}"
                if open_alerts
                else ""
            )
            + "."
            + (
                "\n" + "\n".join(lines)
                if lines
                else " Nothing stands out compared with your usual spending."
            )
        )
        return {"summary": summary, "data": {"unusual": flagged[:10], "alerts": open_alerts}}

    async def recommendations(self, ctx: ToolContext, _: NoArgs) -> dict[str, Any]:
        body = await self._intel.recommendations(ctx.principal)
        items = [
            {"product": i["name"], "family": i["family"], "reasons": i["reasons"]}
            for i in body["items"]
        ]
        head = (
            "Here are your current recommendations:"
            if body["personalised"]
            else "These are popular Aurora products (not personalised — you can allow "
            "Personalisation in Privacy settings):"
        )
        lines = "\n".join(f"- {i['product']}: {i['reasons'][0]}" for i in items)
        return {
            "summary": f"{head}\n{lines}" if items else "You have no recommendations yet.",
            "data": {"personalised": body["personalised"], "items": items},
        }

    async def loan(self, ctx: ToolContext, a: LoanArgs) -> dict[str, Any]:
        r = await self._intel.eligibility(
            ctx.principal, a.product_id, a.amount_inr * 100, a.tenure_months
        )
        emi_minor = int(r["emi"]["amount_minor"])
        verdict = "looks affordable" if r["eligible"] else "does not look affordable right now"
        summary = (
            f"A loan of {inr(a.amount_inr * 100)} over {a.tenure_months} months "
            f"{verdict}: the EMI would be {inr(emi_minor)} and your EMIs would take "
            f"{r['foir_bps'] / 100:.1f}% of your monthly income of "
            f"{inr(int(r['monthly_income']['amount_minor']))} (limit "
            f"{r['foir_limit_bps'] / 100:.0f}%). Total interest would be "
            f"{inr(int(r['total_interest']['amount_minor']))}. The most you could borrow "
            f"over this tenure is about {inr(int(r['max_eligible']['amount_minor']))}."
        )
        if r["reasons"]:
            summary += " " + " ".join(r["reasons"])
        summary += " You can see the full schedule and apply in [Loans](/app/products/loans)."
        return {
            "summary": summary,
            "data": {
                "eligible": r["eligible"],
                "emi": inr(emi_minor),
                "foir_percent": r["foir_bps"] / 100,
                "foir_limit_percent": r["foir_limit_bps"] / 100,
                "max_eligible": inr(int(r["max_eligible"]["amount_minor"])),
                "total_interest": inr(int(r["total_interest"]["amount_minor"])),
                "monthly_income": inr(int(r["monthly_income"]["amount_minor"])),
                "reasons": r["reasons"],
            },
        }

    async def alerts(self, ctx: ToolContext, _: NoArgs) -> dict[str, Any]:
        alerts = await self._core.alerts(ctx.token)
        transfers = await self._core.transfers(ctx.token, 10)
        a_rows = [
            {
                "status": x["status"],
                "amount": inr(x["amount"]["amount_minor"]),
                "date": x["created_at"][:10],
                "your_response": x["customer_response"],
                "reasons": [safe_text(t, 120) for t in x["reasons"] if t],
            }
            for x in alerts[:5]
        ]
        t_rows = [
            {
                "date": t["created_at"][:10],
                "type": t["type"],
                "status": t["status"],
                "amount": inr(t["amount"]["amount_minor"]),
                "reference": safe_text(t.get("reference")),
                "explanation": [safe_text(m, 160) for m in t.get("risk_messages") or []],
            }
            for t in transfers
        ]
        lines = [
            f"- Alert {r['date']} for {r['amount']}: {r['status'].lower()}"
            + (f" — {'; '.join(r['reasons'][:2])}" if r["reasons"] else "")
            for r in a_rows
        ]
        lines += [
            f"- Transfer {t['date']} {t['amount']}: {t['status'].replace('_', ' ').lower()}"
            + (f" — {' '.join(t['explanation'])}" if t["explanation"] else "")
            for t in t_rows[:5]
        ]
        held = [t for t in t_rows if t["status"] in ("HELD", "BLOCKED")]
        head = (
            f"You have {len(held)} held or blocked transfer{'s' if len(held) != 1 else ''}"
            if held
            else "None of your recent transfers is held"
        )
        summary = (
            f"{head} and {len(a_rows)} alert{'s' if len(a_rows) != 1 else ''}. "
            "Held payments are reviewed by our fraud team; you can respond in the "
            "[Security centre](/app/security).\n" + "\n".join(lines)
        )
        return {"summary": summary, "data": {"alerts": a_rows, "transfers": t_rows}}

    async def knowledge(self, ctx: ToolContext, a: KbArgs) -> dict[str, Any]:
        hits = await self._kb.search(a.query)
        if not hits:
            return {"summary": "I couldn't find a help article about that.", "data": {"hits": []}}
        best = hits[0]
        body = best["content"].split("\n", 1)[-1].strip()
        summary = f"From “{best['title']}”:\n{body[:900]}"
        return {
            "summary": summary,
            "data": {
                "hits": [
                    {
                        "title": h["title"],
                        "doc_slug": h["doc_slug"],
                        "score": h["score"],
                        "content": h["content"],
                    }
                    for h in hits
                ]
            },
        }


def serialise(result: dict[str, Any]) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)


def now_ms() -> int:
    return int(time.perf_counter() * 1000)
