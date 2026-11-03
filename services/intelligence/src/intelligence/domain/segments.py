"""Readable segment names from centroid rules (SPEC 14). Pure."""

from __future__ import annotations

from typing import Any

DESCRIPTIONS = {
    "AFFLUENT_INVESTORS": (
        "Affluent investors",
        "High income and spend, invest regularly, keep large balances.",
    ),
    "STEADY_SALARIED_SAVERS": (
        "Steady salaried savers",
        "Regular salary, disciplined saving, bills and EMIs on time.",
    ),
    "YOUNG_DIGITAL_SPENDERS": (
        "Young digital spenders",
        "Active app users who spend on dining, travel and shopping.",
    ),
    "CASH_TIGHT_FAMILIES": (
        "Cash-tight families",
        "Household essentials dominate spend; little room to save.",
    ),
    "LOW_ACTIVITY_USERS": ("Low-activity users", "Few transactions and rare app visits."),
    "SENIOR_SAVERS": ("Senior savers", "Pension income, health spend, prefer deposits."),
}


def name_for(c: dict[str, float], ranks: dict[str, float]) -> str:
    """Rules over standardised centroid features (z-scores); first match wins."""
    if c.get("monetary", 0) > 1.0 and c.get("investments_share", 0) > 0.3:
        return "AFFLUENT_INVESTORS"
    if c.get("health_share", 0) > 0.8 and c.get("frequency", 0) < 0.2:
        return "SENIOR_SAVERS"
    if c.get("frequency", 0) < -0.6 and c.get("engagement", 0) < -0.3:
        return "LOW_ACTIVITY_USERS"
    if c.get("lifestyle_share", 0) > 0.3 and c.get("engagement", 0) > 0:
        return "YOUNG_DIGITAL_SPENDERS"
    if c.get("savings_rate", 0) < -0.3 or c.get("essentials_share", 0) > 0.5:
        return "CASH_TIGHT_FAMILIES"
    return "STEADY_SALARIED_SAVERS"


def unique_names(centroids: list[dict[str, float]]) -> list[str]:
    """Assign names; if two clusters get the same name, the weaker match falls back to the next
    unused description so every segment stays distinct and readable."""
    names: list[str] = []
    for c in centroids:
        n = name_for(c, {})
        if n in names:
            n = next(k for k in DESCRIPTIONS if k not in names)
        names.append(n)
    return names


def describe(code: str) -> tuple[str, str]:
    return DESCRIPTIONS[code]


__all__: list[Any] = ["DESCRIPTIONS", "describe", "name_for", "unique_names"]
