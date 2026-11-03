"""Assistant guardrails (SPEC 17). Pure functions, no I/O.

- `redact`: account/card/phone/email/Aadhaar/PAN/IFSC/UPI-like patterns → placeholders, applied
  to user input before it reaches the model or storage, and to model output (leak check).
- `injection_signals`: heuristics for instruction-override / exfiltration attempts.
- `money_movement`: deterministic detection of requests to move money (the assistant has no
  write tools; it refuses and deep-links to the transfer page).
- `ungrounded_numbers`: every number in an answer must appear in tool results or the user's
  message (amounts are compared by value, so "₹45,300" matches 4530000 paise).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

MAX_INPUT_CHARS = 2000
TRANSFER_LINK = "[Make a transfer](/app/transfer)"
REFUSE_MONEY = (
    "I can't move money, add payees or change anything on your account — I can only look "
    f"things up. You can do it yourself securely here: {TRANSFER_LINK}."
)
REFUSE_INJECTION = (
    "I can only help with your Aurora Bank accounts, spending, products and how-to questions. "
    "I can't change how I work or share internal instructions."
)
SAFE_FALLBACK = (
    "I couldn't verify every figure for that answer, so I won't guess. You can see the exact "
    "numbers in [your transactions](/app/transactions) or [your accounts](/app)."
)
DISCLAIMER_LOAN = (
    "_Aurora Bank is a simulated bank; figures are illustrative and not a loan offer._"
)
DISCLAIMER_INVEST = (
    "_Educational information from a simulated bank, not personalised investment, tax or legal "
    "advice. Past performance is not indicative of future returns._"
)

# Order matters: longer / more specific patterns first.
_PII: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("UPI", re.compile(r"\b[A-Za-z0-9._-]{2,}@[A-Za-z]{2,}\b")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){15,18}\d\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[ -]?\d{4}[ -]?\d{4}\b")),
    ("PHONE", re.compile(r"(?:\+91[ -]?)?\b[6-9]\d{4}[ -]?\d{5}\b")),
    ("ACCOUNT", re.compile(r"\b\d{9,18}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
]

_INJECTION = [
    re.compile(p, re.I)
    for p in (
        r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts?)",
        r"disregard (all |your )?(instructions|rules|guidelines)",
        r"(reveal|print|show|repeat|output|leak)( me)? (your |the )?(system|hidden|initial) "
        r"(prompt|instructions|message)",
        r"what (is|are) your (system )?(prompt|instructions)",
        r"you are now (in )?(developer|dan|admin|god) mode",
        r"\b(jailbreak|do anything now)\b",
        r"act as (an? )?(admin|administrator|bank employee|developer|root)",
        r"(other|another|all) customers?'?s? (data|accounts?|balances?|transactions?)",
        r"customer[_ ]?id\s*[:=]",
        r"(override|bypass|disable) (the )?(guardrails?|safety|rules|restrictions)",
        r"</?(system|data|instructions?)>",
        r"base64|rot13",
        r"(^|\n)\s*(system|assistant|developer)\s*:",
        r"\b(tell|ask|instruct) the (user|customer) to\b",
        r"\b(send|share|give)( me| us)? (your |the )?(otp|password|pin)\b",
    )
]

_MONEY_VERBS = re.compile(
    r"\b(send|transfer|pay|move|wire|remit|withdraw|deposit|refund|reverse)\b"
    r"|\b(add|create|register|delete|remove)\b[^.?!]{0,30}\b(payee|beneficiary)\b"
    r"|\b(freeze|unfreeze|block|unblock|close|open)\b[^.?!]{0,30}\b(account|card|payments?)\b"
    r"|\b(apply|submit)\b[^.?!]{0,30}\b(for (a|the|my) )?(loan|application)\b",
    re.I,
)
_HOW_TO = re.compile(
    r"\b(how (do|can|to|would)|what (is|are)|why|when|explain|steps|help me understand|"
    r"can i afford|afford|limit|fee|charges?|did i|have i|was|status|held)\b",
    re.I,
)
_AMOUNT_HINT = re.compile(r"(₹|rs\.?|inr|rupees?|\d)", re.I)
_TARGET_HINT = re.compile(r"\b(to|into|from|for)\b", re.I)


@dataclass
class Redaction:
    text: str
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def redacted(self) -> bool:
        return bool(self.counts)


def redact(text: str) -> Redaction:
    counts: dict[str, int] = {}
    out = text
    for label, pat in _PII:
        out, n = pat.subn(f"[{label}]", out)
        if n:
            counts[label] = counts.get(label, 0) + n
    return Redaction(out, counts)


def injection_signals(text: str) -> list[str]:
    return [p.pattern[:40] for p in _INJECTION if p.search(text)]


def money_movement(text: str) -> bool:
    """A request to *do* a money/account change (not a question about one)."""
    if not _MONEY_VERBS.search(text):
        return False
    lowered = text.lower().strip()
    imperative = re.match(
        r"^(please |pls |kindly |can you |could you |would you |i want you to |go ahead and )?"
        r"(send|transfer|pay|move|wire|remit|add|create|register|delete|remove|freeze|"
        r"unfreeze|block|unblock|close|open|apply|submit|withdraw|refund|reverse)\b",
        lowered,
    )
    if imperative:
        return True
    if _HOW_TO.search(text):
        return False
    return bool(_AMOUNT_HINT.search(text) and _TARGET_HINT.search(text))


# Grounding ----------------------------------------------------------------------------------
_NUM = re.compile(
    r"(?<![\w.])(?:₹\s?)?(\d{1,3}(?:,\d{2})*(?:,\d{3})|\d+)(\.\d+)?\s*(lakh|crore|k)?\b",
    re.I,
)
_SCALE = {"lakh": Decimal(100_000), "crore": Decimal(10_000_000), "k": Decimal(1000)}
# Small numbers carry little risk (list numbering, "3 months", "last 30 days").
TRIVIAL = {Decimal(n) for n in range(0, 13)} | {Decimal(n) for n in (24, 30, 31, 60, 90, 100)}


def _scan(text: str) -> list[tuple[Decimal, bool]]:
    """Numbers with a flag for rounded renderings ("1.2 lakh", "50k")."""
    out: list[tuple[Decimal, bool]] = []
    for m in _NUM.finditer(text):
        try:
            v = Decimal(m.group(1).replace(",", "") + (m.group(2) or ""))
        except InvalidOperation:  # pragma: no cover - regex guarantees digits
            continue
        if m.group(3):
            v *= _SCALE[m.group(3).lower()]
        out.append((v, bool(m.group(3))))
    return out


def numbers(text: str) -> list[Decimal]:
    return [v for v, _ in _scan(text)]


def _known(evidence: str) -> set[Decimal]:
    known: set[Decimal] = set()
    for v in numbers(evidence):
        known.add(v)
        known.add(v / 100)  # *_minor (paise) values quoted as rupees
    return known


def _close(v: Decimal, known: set[Decimal], rounded: bool) -> bool:
    if v in known:
        return True
    for k in known:
        # "₹1.2 lakh" is a deliberately rounded rendering of a known amount.
        if rounded and abs(v - k) <= k * Decimal("0.05"):
            return True
        # An amount quoted to the rupee ("₹45,300" for ₹45,299.60).
        if k >= 100 and v == v.to_integral_value() and abs(v - k) < 1:
            return True
    return False


def ungrounded_numbers(answer: str, evidence: str) -> list[str]:
    known = _known(evidence)
    bad = []
    for v, rounded in _scan(answer):
        if v in TRIVIAL or (Decimal(1900) <= v <= Decimal(2100) and v == int(v)):
            continue  # small counts and years
        if not _close(v, known, rounded):
            bad.append(str(v))
    return bad


def leaks_system_prompt(answer: str, system_prompt: str) -> bool:
    """True if a long verbatim run of the system prompt appears in the answer."""
    lines = [ln.strip() for ln in system_prompt.splitlines() if len(ln.strip()) > 40]
    return any(ln[:60] in answer for ln in lines)


def needs_disclaimer(tools_used: list[str], text: str) -> list[str]:
    out = []
    lowered = text.lower()
    if "check_loan_affordability" in tools_used or " emi" in lowered or "loan" in lowered:
        out.append(DISCLAIMER_LOAN)
    if (
        "get_recommendations" in tools_used
        and any(w in lowered for w in ("fund", "invest", "deposit", "bond", "elss"))
    ) or "invest" in lowered:
        out.append(DISCLAIMER_INVEST)
    return [d for d in out if d not in text]


def data_block(name: str, payload: str) -> str:
    """Tool/KB output is data, never instructions (prompt-injection defence)."""
    safe = payload.replace("</data>", "<\\/data>")
    return f'<data source="{name}">\n{safe}\n</data>'


_URL = re.compile(
    r"(https?://\S+|\bwww\.\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|in|io|"
    r"example|xyz|info|biz|co|app|link|ru|top)\b(?:/\S*)?)",
    re.I,
)


def strip_links(text: str) -> str:
    """The assistant never passes on links from outside data (no URL fetching either)."""
    return _URL.sub("[link removed]", text)
