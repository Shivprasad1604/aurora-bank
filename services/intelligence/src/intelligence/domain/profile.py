"""Behaviour profile and financial health score (SPEC 14). Formula documented in
docs/data/metrics.md."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

SPEND_CATEGORIES_EXCLUDED = {"Transfers", "Salary", "Interest", "Refunds", "Investments"}


@dataclass
class MonthAgg:
    income: int = 0
    salary_like: int = 0
    spend: int = 0
    emi: int = 0
    by_category: dict[str, int] = field(default_factory=dict)
    end_balance: int | None = None


@dataclass
class Profile:
    monthly_income_minor: int
    income_regularity: float
    monthly_spend_minor: int
    savings_rate: float
    spend_by_category: dict[str, float]
    balance_trend: float
    idle_balance_minor: int
    engagement_score: float
    product_interest: dict[str, int]
    health_score: int
    health_factors: dict[str, Any]
    existing_emis_minor: int
    salary_credits: list[int]
    monthly_spend: list[int]
    monthly_income: list[int]


def health(
    savings_rate: float, spend_cv: float, buffer_months: float
) -> tuple[int, dict[str, Any]]:
    """0–100 = 40% savings rate (target 20%) + 30% spend stability (1 − CV) + 30% emergency buffer
    (target 6 months)."""
    s = min(max(savings_rate, 0.0) / 0.20, 1.0)
    stab = max(0.0, 1.0 - min(spend_cv, 1.0))
    buf = min(max(buffer_months, 0.0) / 6.0, 1.0)
    score = round(100 * (0.4 * s + 0.3 * stab + 0.3 * buf))
    return score, {
        "savings_rate": {
            "value": round(savings_rate, 3),
            "points": round(40 * s),
            "tip": "Aim to save at least 20% of income.",
        },
        "spend_stability": {
            "value": round(1 - spend_cv, 3),
            "points": round(30 * stab),
            "tip": "Steady monthly spending makes budgeting easier.",
        },
        "emergency_buffer_months": {
            "value": round(buffer_months, 1),
            "points": round(30 * buf),
            "tip": "Keep 6 months of expenses easy to reach.",
        },
    }


def build_profile(
    months: list[MonthAgg], balance_now: int, sessions_30d: int, product_views: dict[str, int]
) -> Profile:
    recent = months[-3:] if months else [MonthAgg()]
    incomes = [m.income for m in recent]
    spends = [m.spend for m in recent]
    salary = [m.salary_like for m in months]
    median_income = int(statistics.median(incomes)) if incomes else 0
    mean_income = statistics.mean(incomes) if incomes else 0
    regularity = 0.0
    if mean_income > 0 and len(incomes) > 1:
        regularity = max(0.0, 1.0 - statistics.pstdev(incomes) / mean_income)
    avg_spend = int(statistics.mean(spends)) if spends else 0
    savings_rate = (median_income - avg_spend) / median_income if median_income > 0 else 0.0
    totals: dict[str, int] = {}
    for m in recent:
        for c, v in m.by_category.items():
            totals[c] = totals.get(c, 0) + v
    spend_total = sum(v for c, v in totals.items() if c not in SPEND_CATEGORIES_EXCLUDED) or 1
    shares = {
        c: round(v / spend_total, 4)
        for c, v in sorted(totals.items())
        if c not in SPEND_CATEGORIES_EXCLUDED
    }
    balances = [m.end_balance for m in months if m.end_balance is not None]
    trend = 0.0
    if len(balances) >= 2 and balances[0]:
        trend = (balances[-1] - balances[0]) / max(abs(balances[0]), 1)
    # Idle balance: what has sat above one month of spending.
    idle = max(0, balance_now - avg_spend)
    spend_cv = statistics.pstdev(spends) / avg_spend if avg_spend and len(spends) > 1 else 0.0
    buffer_months = balance_now / avg_spend if avg_spend else 0.0
    score, factors = health(savings_rate, spend_cv, buffer_months)
    return Profile(
        monthly_income_minor=median_income,
        income_regularity=round(regularity, 3),
        monthly_spend_minor=avg_spend,
        savings_rate=round(savings_rate, 4),
        spend_by_category=shares,
        balance_trend=round(trend, 4),
        idle_balance_minor=idle,
        engagement_score=round(min(sessions_30d / 20, 1.0), 3),
        product_interest=product_views,
        health_score=score,
        health_factors=factors,
        existing_emis_minor=int(statistics.mean([m.emi for m in recent])) if recent else 0,
        salary_credits=salary,
        monthly_spend=[m.spend for m in months],
        monthly_income=[m.income for m in months],
    )
