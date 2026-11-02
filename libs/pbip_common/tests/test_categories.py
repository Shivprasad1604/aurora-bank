from pathlib import Path

import pytest
from pbip_common.categories import default_categoriser, packaged_yaml

REPO = Path(__file__).resolve().parents[3]

EXPECTED = {
    "Groceries": ("5411", None),
    "Dining": ("5812", None),
    "Shopping": ("5651", None),
    "Travel": ("4511", None),
    "Fuel": ("5541", None),
    "Utilities": ("4900", None),
    "Rent": ("6513", None),
    "EMI": ("6012", None),
    "Insurance": ("6300", None),
    "Investments": ("6211", None),
    "Entertainment": ("7832", None),
    "Health": ("5912", None),
    "Education": ("8211", None),
    "Transfers": (None, "TRANSFER"),
    "Salary": (None, "SALARY"),
    "Interest": (None, "INTEREST"),
    "Refunds": (None, "REFUND"),
    "Cash": (None, "ATM"),
    "Other": (None, "UPI_IN"),
}


def test_packaged_copy_matches_repository_file() -> None:
    assert packaged_yaml() == (REPO / "data" / "categories.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize(("category", "inputs"), sorted(EXPECTED.items()))
def test_each_category(category: str, inputs: tuple[str | None, str | None]) -> None:
    assert default_categoriser().categorise(*inputs) == category


def test_merchant_code_wins_over_channel() -> None:
    assert default_categoriser().categorise("5651", "REFUND") == "Shopping"
    assert default_categoriser().categorise(None, "PENSION") == "Salary"
    assert len(default_categoriser().names) == 19
