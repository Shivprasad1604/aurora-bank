"""Recommendation pipeline rules (UC12-AC1, AC2, AC5) over randomised customers."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st
from intelligence.domain.recommend import (
    Customer,
    eligible,
    non_personalised,
    recommend,
    suitable,
)

ROOT = Path(__file__).resolve().parents[4]
PRODUCTS: list[dict[str, Any]] = [
    {**p, "status": "ACTIVE", "eligibility": p.get("eligibility") or {}}
    for p in yaml.safe_load((ROOT / "data/products/catalogue.yaml").read_text("utf-8"))["products"]
]
NOW = datetime(2026, 10, 28, tzinfo=UTC)
CATEGORIES = [
    None,
    "CONSERVATIVE",
    "MODERATELY_CONSERVATIVE",
    "MODERATE",
    "MODERATELY_AGGRESSIVE",
    "AGGRESSIVE",
]
SEGMENTS = [
    None,
    "YOUNG_DIGITAL_SPENDERS",
    "STEADY_SALARIED_SAVERS",
    "AFFLUENT_INVESTORS",
    "CASH_TIGHT_FAMILIES",
    "LOW_ACTIVITY_USERS",
    "SENIOR_SAVERS",
]
IDS = [p["id"] for p in PRODUCTS]


@st.composite
def customers(draw: st.DrawFn) -> Customer:
    dismissed = draw(st.dictionaries(st.sampled_from(IDS), st.integers(0, 60), max_size=3))
    return Customer(
        customer_id="c",
        age=draw(st.integers(18, 85)),
        employment_type=draw(st.sampled_from(["SALARIED", "SELF_EMPLOYED", "STUDENT", "RETIRED"])),
        income_band="x",
        monthly_income_minor=draw(st.integers(0, 5_00_000_00)),
        income_regularity=draw(st.floats(0, 1)),
        savings_rate=draw(st.floats(-1, 0.9)),
        idle_balance_minor=draw(st.integers(0, 50_00_000_00)),
        existing_emis_minor=draw(st.integers(0, 2_00_000_00)),
        salary_credits=draw(st.lists(st.integers(0, 3_00_000_00), max_size=6)),
        surplus_minor=draw(st.integers(0, 20_00_000_00)),
        segment_code=draw(st.sampled_from(SEGMENTS)),
        risk_category=draw(st.sampled_from(CATEGORIES)),
        product_views=draw(st.dictionaries(st.sampled_from(IDS), st.integers(1, 9), max_size=4)),
        held=set(draw(st.lists(st.sampled_from(IDS), max_size=4))),
        dismissed={k: NOW - timedelta(days=d) for k, d in dismissed.items()},
        open_fraud_case=draw(st.booleans()),
    )


@pytest.mark.ac("UC12-AC1")
@settings(max_examples=600, deadline=None)
@given(customers())
def test_no_recommendation_violates_rules(c: Customer) -> None:
    recs = recommend(PRODUCTS, c, NOW)
    by_id = {p["id"]: p for p in PRODUCTS}
    assert len(recs) <= 5
    assert sum(r.family == "LOAN" for r in recs) <= 1
    for fam in {r.family for r in recs}:
        assert sum(r.family == fam for r in recs) <= 2
    for r in recs:
        p = by_id[r.product_id]
        assert eligible(p, c)
        assert suitable(p, c)
        assert r.product_id not in c.held
        if r.product_id in c.dismissed:
            assert NOW - c.dismissed[r.product_id] >= timedelta(days=30)
        if c.open_fraud_case:
            assert r.family != "LOAN"
        assert 1 <= len(r.reasons) <= 3


@pytest.mark.ac("UC12-AC2")
@settings(max_examples=300, deadline=None)
@given(customers())
def test_every_recommendation_quotes_a_real_value(c: Customer) -> None:
    for r in recommend(PRODUCTS, c, NOW):
        assert any(re.search(r"₹|\d", reason) for reason in r.reasons)


@pytest.mark.ac("UC12-AC5")
def test_non_personalised_are_labelled_and_generic() -> None:
    recs = non_personalised(PRODUCTS)
    ids = {r.product_id for r in recs}
    assert recs
    assert all(not r.personalised for r in recs)
    assert all("not based on your data" in r.reasons[0] for r in recs)
    assert all(p["risk_level"] == 1 for p in PRODUCTS if p["id"] in ids)


def test_catalogue_has_eighteen_products_with_valid_levels() -> None:
    assert len(PRODUCTS) >= 18
    assert {p["family"] for p in PRODUCTS} == {"LOAN", "INVESTMENT", "SAVINGS", "INSURANCE"}
    assert all(1 <= p["risk_level"] <= 5 for p in PRODUCTS)
