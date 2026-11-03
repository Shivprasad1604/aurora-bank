"""Recommendation pipeline (SPEC UC-12): eligibility → suitability → weighted score →
business rules → diversity → top 5 with reasons quoting real values. Pure and deterministic.

Scoring weights per family live in `WEIGHTS` (config) and are documented in
docs/architecture/recommendations.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from intelligence.domain.investing import max_risk_for
from intelligence.domain.loans import max_eligible_principal, regular_income

TOP_N = 5
MAX_PER_FAMILY = 2
DISMISS_COOLDOWN = timedelta(days=30)
QUOTES_VALUE = re.compile(r"₹|[0-9]")

# Relative weights of the non-affinity components per family (docs/architecture/
# recommendations.md). `segment_affinity` is then set to AFFINITY_WEIGHT and the rest rescaled.
BASE_WEIGHTS: dict[str, dict[str, float]] = {
    "LOAN": {
        "income_regularity": 0.35,
        "affordability": 0.35,
        "segment_affinity": 0.15,
        "page_interest": 0.15,
    },
    "INVESTMENT": {
        "surplus": 0.35,
        "savings_rate": 0.25,
        "segment_affinity": 0.2,
        "page_interest": 0.2,
    },
    "SAVINGS": {"idle_balance": 0.6, "segment_affinity": 0.2, "page_interest": 0.2},
    "INSURANCE": {
        "dependants_proxy": 0.4,
        "income_regularity": 0.3,
        "segment_affinity": 0.15,
        "page_interest": 0.15,
    },
}

# Segment → family affinity (0–1), from segmentation centroids' product mix.
SEGMENT_AFFINITY: dict[str, dict[str, float]] = {
    "YOUNG_DIGITAL_SPENDERS": {"LOAN": 0.6, "INVESTMENT": 0.7, "SAVINGS": 0.4, "INSURANCE": 0.4},
    "STEADY_SALARIED_SAVERS": {"LOAN": 0.6, "INVESTMENT": 0.6, "SAVINGS": 0.5, "INSURANCE": 0.7},
    "AFFLUENT_INVESTORS": {"LOAN": 0.3, "INVESTMENT": 0.9, "SAVINGS": 0.7, "INSURANCE": 0.5},
    "CASH_TIGHT_FAMILIES": {"LOAN": 0.5, "INVESTMENT": 0.2, "SAVINGS": 0.3, "INSURANCE": 0.6},
    "LOW_ACTIVITY_USERS": {"LOAN": 0.2, "INVESTMENT": 0.3, "SAVINGS": 0.5, "INSURANCE": 0.3},
    "SENIOR_SAVERS": {"LOAN": 0.05, "INVESTMENT": 0.8, "SAVINGS": 0.7, "INSURANCE": 0.6},
}


@dataclass
class Customer:
    customer_id: str
    age: int
    employment_type: str
    income_band: str
    monthly_income_minor: int
    income_regularity: float
    savings_rate: float
    idle_balance_minor: int
    existing_emis_minor: int
    salary_credits: list[int]
    surplus_minor: int
    segment_code: str | None
    risk_category: str | None
    product_views: dict[str, int] = field(default_factory=dict)
    held: set[str] = field(default_factory=set)
    dismissed: dict[str, datetime] = field(default_factory=dict)
    open_fraud_case: bool = False
    # Learned per-product affinity of the customer's segment (0–1): adoption rate of each
    # product among the segment's customers, scaled by the segment's best product. Empty →
    # fall back to the static family table.
    affinity: dict[str, float] = field(default_factory=dict)


@dataclass
class Rec:
    product_id: str
    family: str
    name: str
    score: float
    reasons: list[str]
    personalised: bool = True


def inr(minor: int) -> str:
    """₹ in Indian words for reasons: lakh/crore above ₹1 lakh, else grouped rupees."""
    rupees = minor / 100
    if rupees >= 1_00_00_000:
        return f"₹{rupees / 1_00_00_000:.1f} crore"
    if rupees >= 1_00_000:
        return f"₹{rupees / 1_00_000:.1f} lakh"
    from pbip_common.money import group_indian

    return f"₹{group_indian(round(rupees))}"


def eligible(p: dict[str, Any], c: Customer) -> bool:
    e = p.get("eligibility") or {}
    if not e.get("min_age", 0) <= c.age <= e.get("max_age", 120):
        return False
    if c.monthly_income_minor < e.get("min_monthly_income_minor", 0):
        return False
    if e.get("requires_regular_income") and not regular_income(c.salary_credits):
        return False
    if p["family"] == "LOAN":
        months = p["max_tenure_months"]
        if (
            max_eligible_principal(
                c.monthly_income_minor, c.existing_emis_minor, p["rate_bps"], months
            )
            < p["min_amount_minor"]
        ):
            return False
    return True


def suitable(p: dict[str, Any], c: Customer) -> bool:
    """Product risk ≤ the customer's risk level (no profile → only level-1 products)."""
    return int(p["risk_level"]) <= max_risk_for(c.risk_category)


def _components(p: dict[str, Any], c: Customer) -> tuple[dict[str, float], list[str]]:
    fam = p["family"]
    if c.affinity:
        seg = c.affinity.get(p["id"], 0.0)
    else:
        seg = SEGMENT_AFFINITY.get(c.segment_code or "", {}).get(fam, 0.4)
    views = c.product_views.get(p["id"], 0)
    comp: dict[str, float] = {"segment_affinity": seg, "page_interest": min(views / 5, 1.0)}
    reasons: list[str] = []
    if fam == "LOAN":
        cap = max_eligible_principal(
            c.monthly_income_minor, c.existing_emis_minor, p["rate_bps"], p["max_tenure_months"]
        )
        comp["income_regularity"] = c.income_regularity
        comp["affordability"] = min(cap / max(p["max_amount_minor"], 1), 1.0)
        reasons.append(
            f"Your income of about {inr(c.monthly_income_minor)} a month has been "
            "regular for the last 3 months."
        )
        reasons.append(f"You could borrow up to {inr(cap)} within safe EMI limits.")
    elif fam == "INVESTMENT":
        comp["surplus"] = min(c.surplus_minor / 3_00_000_00, 1.0)
        comp["savings_rate"] = min(max(c.savings_rate, 0) / 0.3, 1.0)
        if c.surplus_minor > 0:
            reasons.append(
                f"You could invest about {inr(c.surplus_minor)} after keeping a "
                "3-month emergency buffer."
            )
        if c.savings_rate > 0:
            reasons.append(f"You save about {round(c.savings_rate * 100)}% of your income.")
        if c.risk_category:
            reasons.append(
                f"Matches your {c.risk_category.replace('_', ' ').lower()} risk profile."
            )
    elif fam == "SAVINGS":
        comp["idle_balance"] = min(c.idle_balance_minor / 2_00_000_00, 1.0)
        if c.idle_balance_minor > 0:
            reasons.append(
                f"About {inr(c.idle_balance_minor)} has sat idle in your savings for 3 months."
            )
    else:  # INSURANCE
        comp["dependants_proxy"] = (
            1.0 if c.employment_type in ("SALARIED", "SELF_EMPLOYED") else 0.4
        )
        comp["income_regularity"] = c.income_regularity
        if c.monthly_income_minor > 0:
            reasons.append(f"Protects an income of about {inr(c.monthly_income_minor)} a month.")
    if views:
        reasons.append(
            f"You looked at this product {views} time{'s' if views > 1 else ''} recently."
        )
    return comp, reasons


def score_product(
    p: dict[str, Any], c: Customer, weights: dict[str, dict[str, float]] | None = None
) -> tuple[float, list[str]]:
    comp, reasons = _components(p, c)
    w = (weights or WEIGHTS)[p["family"]]
    score = sum(w[k] * comp.get(k, 0.0) for k in w)
    return round(score, 4), reasons[:3]


def recommend(
    products: list[dict[str, Any]],
    c: Customer,
    now: datetime,
    weights: dict[str, dict[str, float]] | None = None,
) -> list[Rec]:
    candidates: list[Rec] = []
    for p in products:
        if p.get("status", "ACTIVE") != "ACTIVE" or p["id"] in c.held:
            continue
        if (d := c.dismissed.get(p["id"])) and now - d < DISMISS_COOLDOWN:
            continue
        if not (eligible(p, c) and suitable(p, c)):
            continue
        if p["family"] == "LOAN" and c.open_fraud_case:
            continue
        score, reasons = score_product(p, c, weights)
        if any(QUOTES_VALUE.search(x) for x in reasons):  # UC12-AC2: real values only
            candidates.append(Rec(p["id"], p["family"], p["name"], score, reasons))
    candidates.sort(key=lambda r: (-r.score, r.product_id))
    out: list[Rec] = []
    per_family: dict[str, int] = {}
    loans = 0
    for r in candidates:
        if r.family == "LOAN" and loans >= 1:
            continue
        if per_family.get(r.family, 0) >= MAX_PER_FAMILY:
            continue
        out.append(r)
        per_family[r.family] = per_family.get(r.family, 0) + 1
        loans += r.family == "LOAN"
        if len(out) == TOP_N:
            break
    return out


NON_PERSONALISED = ["SV-HIGHYIELD", "FD-1Y", "MF-LIQUID", "INS-HEALTH", "RD-1Y"]


def non_personalised(products: list[dict[str, Any]]) -> list[Rec]:
    """Without PERSONALISATION consent: popular, capital-protected products, clearly labelled."""
    by_id = {p["id"]: p for p in products}
    return [
        Rec(
            pid,
            by_id[pid]["family"],
            by_id[pid]["name"],
            0.0,
            ["A popular choice with Aurora customers (not based on your data)."],
            False,
        )
        for pid in NON_PERSONALISED
        if pid in by_id
    ]


def with_affinity_weight(w: float) -> dict[str, dict[str, float]]:
    """WEIGHTS with `segment_affinity` set to `w` and the other components rescaled so each
    family still sums to 1 (used to choose the configured value offline)."""
    out: dict[str, dict[str, float]] = {}
    for fam, comp in BASE_WEIGHTS.items():
        rest = sum(v for k, v in comp.items() if k != "segment_affinity")
        out[fam] = {
            k: (w if k == "segment_affinity" else v * (1 - w) / rest) for k, v in comp.items()
        }
    return out


def segment_affinity(adoptions: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    """segment → product → adoption rate, scaled to 0–1 by the segment's best product."""
    out: dict[str, dict[str, float]] = {}
    for seg, rates in adoptions.items():
        top = max(rates.values(), default=0.0)
        out[seg] = {pid: (r / top if top > 0 else 0.0) for pid, r in rates.items()}
    return out


# Chosen offline on the train half (docs/testing/reco-eval.md, UC12-AC3).
AFFINITY_WEIGHT = 0.75
WEIGHTS: dict[str, dict[str, float]] = with_affinity_weight(AFFINITY_WEIGHT)
