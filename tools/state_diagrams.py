"""Generate docs/architecture/state-machines.md from the domain transition tables.

The diagrams are drawn from the same tables the code enforces (`TRANSITIONS`,
`ALERT_TRANSITIONS`), so they cannot drift; tests/unit/test_generated_docs.py fails when stale.
`uv run python tools/state_diagrams.py` rewrites the file.
"""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping
from pathlib import Path

from payments_core.domain.fraud_ops.model import ALERT_TRANSITIONS, CaseStatus
from payments_core.domain.transfers.model import TERMINAL, TRANSITIONS

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/architecture/state-machines.md"


def _diagram(
    table: Mapping[object, Iterable[object]], start: object, final: Iterable[object]
) -> str:
    lines = ["```mermaid", "stateDiagram-v2", f"  [*] --> {start}"]
    for src, targets in table.items():
        for dst in sorted(str(t) for t in targets):
            if dst != str(src):
                lines.append(f"  {src} --> {dst}")
    lines += [f"  {f} --> [*]" for f in sorted(str(f) for f in final)]
    lines.append("```")
    return "\n".join(lines)


def render() -> str:
    alert_final = [s for s, t in ALERT_TRANSITIONS.items() if not t]
    case = {
        CaseStatus.OPEN: {CaseStatus.INVESTIGATING, CaseStatus.PENDING_APPROVAL, CaseStatus.CLOSED},
        CaseStatus.INVESTIGATING: {CaseStatus.PENDING_APPROVAL, CaseStatus.CLOSED},
        CaseStatus.PENDING_APPROVAL: {CaseStatus.CLOSED, CaseStatus.INVESTIGATING},
        CaseStatus.CLOSED: set(),
    }
    return "\n".join(
        [
            "# State machines",
            "",
            "Transfer and alert diagrams are generated from the transition tables the domain "
            "enforces (`tools/state_diagrams.py`); a transition not drawn here raises "
            "`IllegalStateTransition` / `Conflict`.",
            "",
            "## Transfer (`payments_core.domain.transfers.model.TRANSITIONS`)",
            "",
            _diagram(TRANSITIONS, "INITIATED", TERMINAL),
            "",
            "Rules beyond the table:",
            "- **OWN and INTERNAL transfers never use the network.** "
            "They go AUTHORISED (or HELD) → POSTED → COMPLETED.",
            "- **EXTERNAL transfers must reserve funds.** "
            "They go FUNDS_RESERVED → SENT_TO_NETWORK. The receiving bank's callback "
            "leads to POSTED → COMPLETED, or REVERSED when it "
            "rejects. With no answer within 30 s, the platform asks for the status, then "
            "reverses.",
            "- **HELD** is the fraud-review state. RELEASE_PAYMENT continues the transfer; "
            "REJECT_PAYMENT returns the funds.",
            "",
            "## Fraud alert (`ALERT_TRANSITIONS`)",
            "",
            _diagram(ALERT_TRANSITIONS, "NEW", alert_final),
            "",
            "## Fraud case",
            "",
            "A case gathers a customer's alerts. Closing a case with more than ₹1,00,000 at risk "
            "goes to PENDING_APPROVAL, and a *different* supervisor must approve it "
            "(maker-checker, UC10-AC4).",
            "",
            _diagram(case, "OPEN", [CaseStatus.CLOSED]),
            "",
        ]
    )


def main() -> None:
    text = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text("utf-8") != text:
            sys.stderr.write("state-machines.md is stale: run tools/state_diagrams.py\n")
            sys.exit(1)
        return
    OUT.write_text(text, "utf-8", newline="\n")
    sys.stdout.write(f"wrote {OUT.relative_to(ROOT)}\n")


if __name__ == "__main__":
    main()
