"""Loan maths (SPEC UC-06): EMI, FOIR-based eligibility, amortisation. Pure functions.

EMI = P·r·(1+r)^n / ((1+r)^n − 1), r = annual rate / 12 / 100. Computed with Decimal at 40
digits and rounded HALF_EVEN to the paisa only at the end.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Decimal, localcontext

FOIR_LIMIT_BPS = 5000  # 50%
FOIR_LIMIT_HIGH_INCOME_BPS = 5500  # 55% when income > ₹1,00,000/month
HIGH_INCOME_MINOR = 1_00_000_00
MIN_AGE, MAX_AGE = 21, 60


def _monthly_rate(rate_bps: int) -> Decimal:
    return Decimal(rate_bps) / Decimal(10_000) / Decimal(12)


def emi_exact(principal_minor: int, rate_bps: int, months: int) -> Decimal:
    if months <= 0 or principal_minor < 0:
        raise ValueError("months must be positive and principal non-negative")
    with localcontext() as ctx:
        ctx.prec = 40
        if rate_bps == 0:
            return Decimal(principal_minor) / months
        r = _monthly_rate(rate_bps)
        f = (1 + r) ** months
        return Decimal(principal_minor) * r * f / (f - 1)


def emi(principal_minor: int, rate_bps: int, months: int) -> int:
    """EMI in paise, HALF_EVEN."""
    return int(emi_exact(principal_minor, rate_bps, months).quantize(Decimal(1), ROUND_HALF_EVEN))


def principal_for_emi(emi_minor: int, rate_bps: int, months: int) -> int:
    """Largest principal (paise) whose EMI does not exceed `emi_minor`."""
    if emi_minor <= 0:
        return 0
    with localcontext() as ctx:
        ctx.prec = 40
        if rate_bps == 0:
            p = Decimal(emi_minor) * months
        else:
            r = _monthly_rate(rate_bps)
            f = (1 + r) ** months
            p = Decimal(emi_minor) * (f - 1) / (r * f)
        principal = int(p.to_integral_value(rounding=ROUND_FLOOR))
    while principal > 0 and emi(principal, rate_bps, months) > emi_minor:
        principal -= 1
    return principal


def foir_limit_bps(monthly_income_minor: int) -> int:
    return (
        FOIR_LIMIT_HIGH_INCOME_BPS if monthly_income_minor > HIGH_INCOME_MINOR else FOIR_LIMIT_BPS
    )


def max_eligible_principal(
    monthly_income_minor: int, existing_emis_minor: int, rate_bps: int, months: int
) -> int:
    """FOIR = (existing EMIs + new EMI) / income ≤ 50% (55% above ₹1,00,000/month)."""
    room = (
        monthly_income_minor * foir_limit_bps(monthly_income_minor) // 10_000 - existing_emis_minor
    )
    return principal_for_emi(room, rate_bps, months) if room > 0 else 0


@dataclass(frozen=True, slots=True)
class Installment:
    month: int
    emi_minor: int
    principal_minor: int
    interest_minor: int
    balance_minor: int


def amortisation(principal_minor: int, rate_bps: int, months: int) -> list[Installment]:
    """Interest rounded HALF_EVEN each month; the last instalment absorbs the remainder so the
    balance ends at exactly zero."""
    pay = emi(principal_minor, rate_bps, months)
    r = _monthly_rate(rate_bps)
    balance = principal_minor
    out: list[Installment] = []
    for m in range(1, months + 1):
        interest = int((Decimal(balance) * r).quantize(Decimal(1), ROUND_HALF_EVEN))
        # Paisa rounding of the EMI drifts on small, long, high-rate loans; clamp so no row
        # repays a negative principal or overshoots the balance.
        principal_part = min(max(pay - interest, 0), balance) if m < months else balance
        payment = principal_part + interest
        balance -= principal_part
        out.append(Installment(m, payment, principal_part, interest, balance))
    return out


def total_interest(principal_minor: int, rate_bps: int, months: int) -> int:
    return sum(i.interest_minor for i in amortisation(principal_minor, rate_bps, months))


@dataclass(frozen=True, slots=True)
class Eligibility:
    eligible: bool
    reasons: list[str]
    foir_bps: int
    foir_limit_bps: int
    max_principal_minor: int
    emi_minor: int


def check_eligibility(
    *,
    age: int,
    monthly_income_minor: int,
    regular_income: bool,
    existing_emis_minor: int,
    principal_minor: int,
    rate_bps: int,
    months: int,
    requires_regular_income: bool = True,
) -> Eligibility:
    reasons: list[str] = []
    new_emi = emi(principal_minor, rate_bps, months)
    limit = foir_limit_bps(monthly_income_minor)
    foir = (
        (existing_emis_minor + new_emi) * 10_000 // monthly_income_minor
        if monthly_income_minor > 0
        else 10_000_000
    )
    if not MIN_AGE <= age <= MAX_AGE:
        reasons.append(f"Age must be between {MIN_AGE} and {MAX_AGE}.")
    if requires_regular_income and not regular_income:
        reasons.append("We need a regular salary-like credit in each of the last 3 months.")
    if foir > limit:
        reasons.append(
            f"Your EMIs would be {foir / 100:.1f}% of income; the limit is {limit / 100:.0f}%."
        )
    return Eligibility(
        not reasons,
        reasons,
        foir,
        limit,
        max_eligible_principal(monthly_income_minor, existing_emis_minor, rate_bps, months),
        new_emi,
    )


def regular_income(monthly_credits_minor: list[int]) -> bool:
    """Salary-like credit in each of the last 3 months, each within ±20% of their median."""
    last = monthly_credits_minor[-3:]
    if len(last) < 3 or min(last) <= 0:
        return False
    median = sorted(last)[1]
    return all(abs(x - median) <= median * 0.2 for x in last)
