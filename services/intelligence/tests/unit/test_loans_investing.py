"""Loans (UC-06) and investments (UC-07) pure functions."""

from __future__ import annotations

from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st
from intelligence.domain import investing, loans

# (principal ₹, rate bps, months, EMI paise) — exact values, ROUND_HALF_EVEN to the paisa,
# cross-checked with rational arithmetic below and against published calculators.
EMI_CASES = [
    (1_00_000, 1200, 12, 8_884_88),
    (10_00_000, 1000, 12, 87_915_89),
    (5_00_000, 1050, 60, 10_746_95),
    (20_00_000, 850, 240, 17_356_46),
    (50_00_000, 865, 360, 38_978_46),
    (3_00_000, 1199, 36, 9_962_86),
    (8_00_000, 925, 84, 12_972_99),
    (15_00_000, 1050, 120, 20_240_25),
    (50_000, 1800, 6, 8_776_26),
    (2_50_000, 1400, 24, 12_003_22),
    (1_00_00_000, 840, 300, 79_849_94),
    (1_000, 1200, 1, 1_010_00),
    (7_50_000, 999, 48, 19_018_34),
    (1_23_456, 1111, 18, 7_477_66),
    (40_00_000, 950, 180, 41_768_99),
]


@pytest.mark.ac("UC12-AC4")
@pytest.mark.parametrize(("rupees", "bps", "months", "expected"), EMI_CASES)
def test_emi_reference_cases_to_the_paisa(
    rupees: int, bps: int, months: int, expected: int
) -> None:
    assert loans.emi(rupees * 100, bps, months) == expected


@pytest.mark.ac("UC12-AC4")
@pytest.mark.parametrize(("rupees", "bps", "months", "expected"), EMI_CASES)
def test_reference_values_match_rational_formula(
    rupees: int, bps: int, months: int, expected: int
) -> None:
    r = Fraction(bps, 120_000)
    f = (1 + r) ** months
    exact = Fraction(rupees * 100) * r * f / (f - 1)
    assert abs(exact - expected) <= Fraction(1, 2)


@given(st.integers(1_000_00, 5_00_00_000_00), st.integers(100, 3000), st.integers(1, 360))
def test_amortisation_repays_principal_exactly(p: int, bps: int, months: int) -> None:
    sched = loans.amortisation(p, bps, months)
    assert len(sched) == months
    assert sum(i.principal_minor for i in sched) == p
    assert sched[-1].balance_minor == 0
    assert all(i.interest_minor >= 0 and i.principal_minor >= 0 for i in sched)
    assert loans.total_interest(p, bps, months) == sum(i.interest_minor for i in sched)


def test_foir_limits_and_max_principal() -> None:
    assert loans.foir_limit_bps(50_000_00) == 5000
    assert loans.foir_limit_bps(1_00_000_01) == 5500
    cap = loans.max_eligible_principal(1_00_000_00, 10_000_00, 1050, 60)
    # The EMI on the cap fits within 50% FOIR.
    assert loans.emi(cap, 1050, 60) + 10_000_00 <= 50_000_00
    assert loans.emi(cap + 10_000_00, 1050, 60) + 10_000_00 > 50_000_00


def test_eligibility_reasons() -> None:
    ok = loans.check_eligibility(
        age=30,
        monthly_income_minor=1_00_000_00,
        regular_income=True,
        existing_emis_minor=0,
        principal_minor=5_00_000_00,
        rate_bps=1050,
        months=60,
    )
    assert ok.eligible and ok.foir_bps < 5000
    bad = loans.check_eligibility(
        age=65,
        monthly_income_minor=20_000_00,
        regular_income=False,
        existing_emis_minor=5_000_00,
        principal_minor=10_00_000_00,
        rate_bps=1200,
        months=36,
    )
    assert not bad.eligible and len(bad.reasons) == 3


def test_regular_income_rule() -> None:
    assert loans.regular_income([50_000_00, 52_000_00, 49_000_00])
    assert not loans.regular_income([50_000_00, 0, 50_000_00])
    assert not loans.regular_income([50_000_00, 70_000_00, 50_000_00])
    assert not loans.regular_income([50_000_00, 50_000_00])


def test_risk_questionnaire_bands() -> None:
    ids = [str(q["id"]) for q in investing.QUESTIONS]
    assert len(ids) == 8
    lo = investing.score_answers(dict.fromkeys(ids, 0))
    hi = investing.score_answers(dict.fromkeys(ids, 4))
    assert (lo.score, lo.category, lo.max_product_risk) == (8, "CONSERVATIVE", 1)
    assert (hi.score, hi.category, hi.max_product_risk) == (40, "AGGRESSIVE", 5)
    assert investing.score_answers(dict.fromkeys(ids, 2)).category == "MODERATE"
    with pytest.raises(ValueError, match="answer all 8"):
        investing.score_answers({"q1": 1})


def test_allocation_and_surplus() -> None:
    alloc = investing.allocation("CONSERVATIVE", 1_00_000_00)
    debt = next(a for a in alloc if a["asset_class"] == "Deposits & debt")
    equity = next(a for a in alloc if a["asset_class"] == "Equity")
    assert 70 <= int(str(debt["suggested_pct"])) <= 90
    assert int(str(equity["max_pct"])) <= 10
    # ₹60k surplus a month for 3 months; the ₹1.2L buffer is covered by idle balance.
    s = investing.investable_surplus([1_00_000_00] * 3, [40_000_00] * 3, 2_00_000_00)
    assert s == 3 * 60_000_00
    assert investing.investable_surplus([], [], 0) == 0
    assert "not investment advice" in investing.DISCLAIMER
