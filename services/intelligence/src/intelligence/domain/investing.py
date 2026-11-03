"""Risk profile questionnaire (UC-07), suitability, allocation bands and disclaimers."""

from __future__ import annotations

from dataclasses import dataclass

DISCLAIMER = (
    "Aurora Bank is a simulated bank. This is educational information, not investment "
    "advice. Past performance is not indicative of future returns."
)

QUESTIONS: list[dict[str, object]] = [
    {
        "id": "q1",
        "text": "How long do you plan to keep this money invested?",
        "options": ["Under 1 year", "1–3 years", "3–5 years", "5–10 years", "Over 10 years"],
    },
    {
        "id": "q2",
        "text": "If your investment fell 20% in a month, what would you do?",
        "options": [
            "Sell everything",
            "Sell some",
            "Do nothing",
            "Buy a little more",
            "Buy a lot more",
        ],
    },
    {
        "id": "q3",
        "text": "What is your main goal?",
        "options": [
            "Protect my capital",
            "Regular income",
            "Balanced growth",
            "Long-term growth",
            "Maximum growth",
        ],
    },
    {
        "id": "q4",
        "text": "How much investing experience do you have?",
        "options": [
            "None",
            "Deposits only",
            "Some mutual funds",
            "Regular investor",
            "Experienced in equities",
        ],
    },
    {
        "id": "q5",
        "text": "How stable is your income?",
        "options": ["Very unstable", "Unstable", "Somewhat stable", "Stable", "Very stable"],
    },
    {
        "id": "q6",
        "text": "How many months of expenses do you hold in savings?",
        "options": ["Under 1", "1–3", "3–6", "6–12", "Over 12"],
    },
    {
        "id": "q7",
        "text": "What share of your savings is this investment?",
        "options": ["Over 75%", "50–75%", "25–50%", "10–25%", "Under 10%"],
    },
    {
        "id": "q8",
        "text": "Which yearly outcome range would you accept?",
        "options": ["0% to +5%", "−3% to +8%", "−8% to +14%", "−15% to +22%", "−25% to +35%"],
    },
]

CATEGORIES = [
    (14, "CONSERVATIVE", 1),
    (20, "MODERATELY_CONSERVATIVE", 2),
    (27, "MODERATE", 3),
    (33, "MODERATELY_AGGRESSIVE", 4),
    (40, "AGGRESSIVE", 5),
]

# Allocation bands by category: (low %, high %) per asset class.
ALLOCATION: dict[str, dict[str, tuple[int, int]]] = {
    "CONSERVATIVE": {"Deposits & debt": (70, 90), "Hybrid": (0, 20), "Equity": (0, 10)},
    "MODERATELY_CONSERVATIVE": {
        "Deposits & debt": (55, 75),
        "Hybrid": (10, 25),
        "Equity": (10, 25),
    },
    "MODERATE": {"Deposits & debt": (35, 55), "Hybrid": (15, 30), "Equity": (25, 45)},
    "MODERATELY_AGGRESSIVE": {"Deposits & debt": (20, 35), "Hybrid": (10, 25), "Equity": (45, 65)},
    "AGGRESSIVE": {"Deposits & debt": (5, 20), "Hybrid": (5, 20), "Equity": (65, 85)},
}


@dataclass(frozen=True, slots=True)
class RiskProfile:
    score: int
    category: str
    max_product_risk: int


def score_answers(answers: dict[str, int]) -> RiskProfile:
    """Each answer is an option index 0–4 (worth 1–5 points); 8 answers → score 8–40."""
    ids = [str(q["id"]) for q in QUESTIONS]
    if set(answers) != set(ids) or any(not 0 <= int(v) <= 4 for v in answers.values()):
        raise ValueError("answer all 8 questions with an option 0–4")
    score = sum(int(v) + 1 for v in answers.values())
    for upper, name, level in CATEGORIES:
        if score <= upper:
            return RiskProfile(score, name, level)
    raise AssertionError("unreachable")


def max_risk_for(category: str | None) -> int:
    """Without a risk profile only capital-protected products (level 1) are suitable."""
    return next((lvl for _, name, lvl in CATEGORIES if name == category), 1)


def investable_surplus(
    monthly_income: list[int], monthly_spend: list[int], idle_balance_minor: int
) -> int:
    """Average monthly (income − spend) over 3 months, minus a 3-month emergency buffer that
    is not yet covered by idle balance."""
    inc, sp = monthly_income[-3:], monthly_spend[-3:]
    if not inc or not sp:
        return 0
    avg_surplus = (sum(inc) - sum(sp)) // max(len(inc), 1)
    buffer = 3 * (sum(sp) // len(sp))
    shortfall = max(0, buffer - idle_balance_minor)
    return max(0, avg_surplus * 3 - shortfall)


def allocation(category: str, surplus_minor: int) -> list[dict[str, object]]:
    bands = ALLOCATION[category]
    out = []
    for asset, (lo, hi) in bands.items():
        mid = (lo + hi) // 2
        out.append(
            {
                "asset_class": asset,
                "min_pct": lo,
                "max_pct": hi,
                "suggested_pct": mid,
                "suggested_amount_minor": surplus_minor * mid // 100,
            }
        )
    return out
