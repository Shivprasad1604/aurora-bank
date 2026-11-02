from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pbip_common.money import (
    CurrencyMismatchError,
    Money,
    MoneyModel,
    group_indian,
    gst_on,
)
from pydantic import ValidationError

amounts = st.integers(min_value=-(10**15), max_value=10**15)


def test_float_construction_raises() -> None:
    with pytest.raises(TypeError):
        Money(10.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Money.from_major(10.5)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        Money(True)


def test_currency_mismatch() -> None:
    with pytest.raises(CurrencyMismatchError):
        Money(1, "INR") + Money(1, "USD")


@given(amounts, amounts)
def test_addition_commutative(a: int, b: int) -> None:
    assert Money(a) + Money(b) == Money(b) + Money(a)


@given(amounts, amounts, amounts)
def test_addition_associative(a: int, b: int, c: int) -> None:
    assert (Money(a) + Money(b)) + Money(c) == Money(a) + (Money(b) + Money(c))


@given(amounts, amounts)
def test_sub_inverse_of_add(a: int, b: int) -> None:
    assert (Money(a) + Money(b)) - Money(b) == Money(a)


@given(amounts)
def test_zero_identity_and_negation(a: int) -> None:
    assert Money(a) + Money.zero() == Money(a)
    assert Money(a) + (-Money(a)) == Money.zero()


@given(st.integers(min_value=0, max_value=10**12))
def test_from_major_roundtrip(minor: int) -> None:
    m = Money(minor)
    assert Money.from_major(m.to_major()) == m


@pytest.mark.parametrize(
    ("major", "expected"),
    [("0.005", 0), ("0.015", 2), ("0.025", 2), ("1.235", 124), ("1.245", 124), ("-0.015", -2)],
)
def test_from_major_half_even(major: str, expected: int) -> None:
    assert Money.from_major(Decimal(major)).amount_minor == expected


@pytest.mark.parametrize(
    ("minor", "text"),
    [
        (0, "₹0.00"),
        (100, "₹1.00"),
        (1_00_000_00, "₹1,00,000.00"),
        (12_34_56_789_00, "₹12,34,56,789.00"),
        (-2_50, "-₹2.50"),
        (999_99, "₹999.99"),
    ],
)
def test_en_in_format(minor: int, text: str) -> None:
    assert Money(minor).format_en_in() == text


@given(st.integers(min_value=0, max_value=10**15))
def test_group_indian_digits_preserved(n: int) -> None:
    assert group_indian(n).replace(",", "") == str(n)


def test_gst_on_fees() -> None:
    # External fee bands (SPEC UC-04): ₹2.50 → GST ₹0.45; ₹5 → GST ₹0.90
    assert gst_on(Money(250)) == Money(45)
    assert gst_on(Money(500)) == Money(90)


@given(st.integers(min_value=0, max_value=10**12), st.integers(min_value=0, max_value=10_000))
def test_percent_bps_bounded(amount: int, bps: int) -> None:
    result = Money(amount).percent_bps(bps)
    exact = Decimal(amount) * bps / 10_000
    assert abs(Decimal(result.amount_minor) - exact) <= Decimal("0.5")


def test_money_model_rejects_float_and_strings() -> None:
    with pytest.raises(ValidationError):
        MoneyModel.model_validate({"amount_minor": 100.0, "currency": "INR"})
    with pytest.raises(ValidationError):
        MoneyModel.model_validate({"amount_minor": "100", "currency": "INR"})
    with pytest.raises(ValidationError):
        MoneyModel.model_validate({"amount_minor": 100, "currency": "INR", "x": 1})
    assert MoneyModel.model_validate({"amount_minor": 100}).to_money() == Money(100)


def test_mul_rejects_non_int() -> None:
    with pytest.raises(TypeError):
        Money(100) * 1.5  # type: ignore[operator]
    assert Money(100) * 3 == Money(300)
