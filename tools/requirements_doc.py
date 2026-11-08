# ruff: noqa: E501  (story text is prose data, kept on one line per story)
"""Generate docs/business/requirements.md from SPEC section 6 (use cases and ACs).

The story text lives here; the rules and acceptance criteria are copied from the SPEC, so the
business document and the tests (tagged with the same AC ids) cannot disagree. A staleness test
(tests/unit/test_generated_docs.py) fails when the SPEC changes and this file does not.
`uv run python tools/requirements_doc.py` rewrites it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs/SPEC.md"
OUT = ROOT / "docs/business/requirements.md"

# use case id -> (title, [(actor, story), ...]) ; wording is ours, criteria come from the SPEC
STORIES: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "UC-05": (
        "Manage payees",
        [
            (
                "customer",
                "add a payee and see whether the name matches the account, so that I do not pay the wrong person",
            ),
            (
                "customer",
                "confirm a new payee with a one-time password, so that nobody can add one for me",
            ),
            ("customer", "delete a payee I no longer use, so that my list stays safe and tidy"),
        ],
    ),
    "UC-04": (
        "Transfer money",
        [
            (
                "customer",
                "move money between my accounts, to another Aurora customer and to another bank, so that I can pay anyone",
            ),
            (
                "customer",
                "review fees and confirm with an OTP tied to the amount and payee, so that I know exactly what I authorise",
            ),
            (
                "customer",
                "see the live status and a clear reason when a payment is returned, so that I am never left guessing",
            ),
        ],
    ),
    "UC-09": (
        "Fraud detection",
        [
            (
                "customer",
                "have risky payments challenged or held before the money leaves, so that scammers cannot drain my account",
            ),
            (
                "fraud analyst",
                "see why a payment was flagged, so that I can decide quickly and defend the decision",
            ),
            (
                "fraud supervisor",
                "test a new rule on past data and approve it before it goes live, so that rule changes are safe",
            ),
            (
                "fraud supervisor",
                "compare a challenger model with the champion and roll back if needed, so that model changes are safe",
            ),
        ],
    ),
    "UC-10": (
        "Fraud alert management",
        [
            (
                "customer",
                "answer “Was this you?” and freeze outgoing payments if it was not, so that I can stop fraud myself",
            ),
            (
                "fraud analyst",
                "work an alert queue ordered by priority and SLA, so that the riskiest cases are handled first",
            ),
            (
                "fraud analyst",
                "release, reject, block a payee or freeze, and request reimbursement, so that I can resolve a case",
            ),
            (
                "fraud supervisor",
                "approve high-value closures and reimbursements made by someone else, so that no one decides alone",
            ),
        ],
    ),
    "UC-11": (
        "Customer behaviour analytics",
        [
            (
                "data analyst",
                "see usage, spending patterns and segments in aggregate and pseudonymised, so that I can improve the product without seeing individuals",
            ),
            (
                "customer",
                "choose whether my usage is analysed, so that my data is used only with my consent",
            ),
        ],
    ),
    "UC-12": (
        "Recommendations, loans and investments",
        [
            (
                "customer",
                "get product suggestions with the reason for each, so that I understand why I am seeing them",
            ),
            (
                "customer",
                "calculate an EMI, check eligibility and apply for a loan, so that I can plan a borrowing",
            ),
            (
                "customer",
                "answer a risk questionnaire and see suitable investments, so that I am not shown products that do not fit me",
            ),
            (
                "data analyst",
                "measure how recommendations perform, so that I can tell whether they help",
            ),
        ],
    ),
    "UC-08": (
        "AI banking assistant",
        [
            (
                "customer",
                "ask questions about my money in plain language and get answers I can trust, so that I do not have to dig through screens",
            ),
            ("customer", "know the assistant cannot move money, so that I stay in control"),
            (
                "data analyst",
                "review assistant usage and quality with customer details removed, so that I can improve it",
            ),
        ],
    ),
}

ACTORS = ["Customer", "Fraud analyst", "Fraud supervisor", "Data analyst", "Compliance officer"]
# use case -> role column marks: P primary, S secondary (✔ participates), '' none
MATRIX: dict[str, list[str]] = {
    "UC-05 Manage payees": ["P", "", "", "", "S"],
    "UC-04 Transfer money": ["P", "", "", "", "S"],
    "UC-09 Fraud detection": ["S", "P", "P", "", "S"],
    "UC-10 Fraud alert management": ["P", "P", "P", "", "S"],
    "UC-11 Behaviour analytics": ["S", "", "", "P", ""],
    "UC-12 Recommendations, loans, investments": ["P", "", "", "S", ""],
    "UC-08 AI assistant": ["P", "", "", "S", ""],
}
MARK = {"P": "● primary", "S": "○ involved", "": ""}


def spec_sections() -> dict[str, tuple[str, str, list[str]]]:
    """UC id -> (heading title, rules line(s), [AC line, ...]) from SPEC section 6."""
    text = SPEC.read_text("utf-8")
    start = text.index("## 6. Use cases and acceptance criteria")
    end = text.index("\n## 7.", start)
    out: dict[str, tuple[str, str, list[str]]] = {}
    for block in re.split(r"\n### ", text[start:end])[1:]:
        head, _, body = block.partition("\n")
        m = re.match(r"(UC-\d+)\s+(.*)", head)
        if not m:
            continue
        rules = [ln for ln in body.splitlines() if ln.startswith("**Rules:**")]
        acs = [ln[2:] for ln in body.splitlines() if re.match(r"- UC\d+-AC\d+:", ln)]
        out[m.group(1)] = (m.group(2), rules[0] if rules else "", acs)
    return out


def render() -> str:
    spec = spec_sections()
    lines = [
        "# Requirements and user stories",
        "",
        "Generated by `tools/requirements_doc.py` from SPEC section 6; do not edit by hand. "
        "Each acceptance criterion (AC) is tagged on its tests; "
        "[../testing/ac-traceability.md](../testing/ac-traceability.md) lists the passing tests "
        "for every AC.",
        "",
        "## Scope",
        "Aurora Bank is a **simulated** retail bank with a staff console, Aurora Ops. It covers "
        "payments on a double-entry ledger, real-time fraud prevention and case management, "
        "customer behaviour analytics, product recommendations and a read-only AI assistant. "
        "It uses synthetic data and a fictional brand only. Out of scope: real payment rails, "
        "real SMS and email, cards, onboarding and KYC, real investment orders, loan "
        "disbursement, and scheduled transfers (see the README).",
        "",
        "## Actors and roles",
        "| Role | Can do |",
        "|---|---|",
        "| Customer | Own accounts, payees, transfers, alerts, products, assistant and consent |",
        "| Fraud analyst | Alert queue and assigned cases; case actions except high-value closure and "
        "unfreeze; draft rules and run backtests |",
        "| Fraud supervisor | Analyst rights, plus approving high-value closures, rules and models, and unfreezing |",
        "| Data analyst | Behaviour, recommendation and assistant analytics (aggregated, pseudonymised) |",
        "| Compliance officer | Read-only audit log, case, rule and model history, and audit export |",
        "",
        "Every API is checked for role at the BFF **and** in the service, and objects of other "
        "customers return 404 ([authorization matrix](../security/authz-matrix.md)).",
        "",
        "## Actor-to-use-case matrix",
        "| Use case | " + " | ".join(ACTORS) + " |",
        "|---|" + "---|" * len(ACTORS),
    ]
    for uc, marks in MATRIX.items():
        lines.append(f"| {uc} | " + " | ".join(MARK[m] for m in marks) + " |")
    lines += [
        "",
        "## Non-functional requirements",
        "See the targets and how each is verified in "
        "[the performance report](../testing/performance-report.md) and SPEC section 20.",
        "",
    ]
    for uc, (title, stories) in STORIES.items():
        _heading, rules, acs = spec[uc]
        lines += [f"## {uc} {title}", "", "**User stories**"]
        lines += [f"- As a {actor}, I want to {story}." for actor, story in stories]
        if rules:
            lines += ["", rules]
        lines += ["", "**Acceptance criteria**"] + [f"- {a}" for a in acs] + [""]
    return "\n".join(lines)


def main() -> None:
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text("utf-8") != text:
            sys.stderr.write("requirements.md is stale: run tools/requirements_doc.py\n")
            sys.exit(1)
        return
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, "utf-8", newline="\n")
    sys.stdout.write(f"wrote {OUT.relative_to(ROOT)} ({len(STORIES)} use cases)\n")


if __name__ == "__main__":
    main()
