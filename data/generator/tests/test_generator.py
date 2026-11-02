import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest
from pbip_generator.cli import main
from pbip_generator.core import GenConfig, Generator, fee_for_external, risk_category
from pbip_generator.fixtures import FIXTURES, write_fixtures
from pbip_generator.fraud import SCENARIOS
from pbip_generator.io import digest


@pytest.fixture(scope="module")
def small() -> dict[str, list[dict[str, Any]]]:
    return Generator(GenConfig.small(seed=7)).run()


def test_deterministic_per_seed() -> None:
    a = digest(Generator(GenConfig(customers=40, months=2, seed=1)).run())
    b = digest(Generator(GenConfig(customers=40, months=2, seed=1)).run())
    c = digest(Generator(GenConfig(customers=40, months=2, seed=2)).run())
    assert a == b
    assert a != c


def test_balances_never_negative(small: dict[str, list[dict[str, Any]]]) -> None:
    assert all(t["balance_after_minor"] >= 0 for t in small["transactions"])
    assert all(
        isinstance(t["amount_minor"], int) and t["amount_minor"] > 0 for t in small["transactions"]
    )


def test_balances_replay_consistently(small: dict[str, list[dict[str, Any]]]) -> None:
    """Opening balance + Σ credited − Σ debits = final balance_after, per account."""
    opening = {a["account_id"]: a["opening_balance_minor"] for a in small["accounts"]}
    last: dict[str, int] = {}
    running = dict(opening)
    for t in small["transactions"]:  # rows are emitted in replay order
        sign = 1 if t["direction"] == "CR" else -1
        running[t["account_id"]] += sign * t["amount_minor"]
        last[t["account_id"]] = t["balance_after_minor"]
    for acct, bal in last.items():
        assert running[acct] == bal


def test_demo_customers_present_and_clean(small: dict[str, list[dict[str, Any]]]) -> None:
    usernames = [c["username"] for c in small["customers"][:6]]
    assert usernames == [
        "asha.verma",
        "rahul.mehta",
        "meera.iyer",
        "vikram.singh",
        "priya.nair",
        "arjun.rao",
    ]
    demo_ids = {c["customer_id"] for c in small["customers"][:6]}
    assert not any(t["is_fraud"] for t in small["transfers"] if t["customer_id"] in demo_ids)


def test_fraud_labelled_and_all_scenarios_present(small: dict[str, list[dict[str, Any]]]) -> None:
    fraud = [t for t in small["transfers"] if t["is_fraud"]]
    assert {t["scenario"] for t in fraud} >= set(SCENARIOS) - {
        "large_existing_unusual_hour",
        "subtle_new_device",
    }
    labels = {lab["entity_id"]: lab for lab in small["fraud_labels"]}
    for t in fraud:
        assert labels[t["transfer_id"]]["label"] == SCENARIOS[t["scenario"]][1]
    assert any(t["subtle"] for t in fraud)


def test_fees_on_external_only(small: dict[str, list[dict[str, Any]]]) -> None:
    for t in small["transfers"]:
        if t["type"] == "EXTERNAL":
            assert (t["fee_minor"], t["tax_minor"]) == fee_for_external(t["amount_minor"])
        else:
            assert t["fee_minor"] == t["tax_minor"] == 0


def test_fee_boundaries() -> None:
    assert fee_for_external(9_999_99) == (250, 45)
    assert fee_for_external(10_000_00) == (500, 90)


def test_internal_transfers_credit_recipient(small: dict[str, list[dict[str, Any]]]) -> None:
    credited = defaultdict(int)
    for t in small["transactions"]:
        if t["transfer_id"] and t["direction"] == "CR":
            credited[t["transfer_id"]] += t["amount_minor"]
    for t in small["transfers"]:
        if t["type"] in ("INTERNAL", "OWN"):
            assert credited[t["transfer_id"]] == t["amount_minor"]


def test_clickstream_has_no_pii(small: dict[str, list[dict[str, Any]]]) -> None:
    names = {c["display_name"] for c in small["customers"]}
    emails = {c["email"] for c in small["customers"]}
    numbers = {a["account_number"] for a in small["accounts"]}
    for e in small["clickstream"][:5000]:
        text = json.dumps(e, default=str)
        assert not any(n in text for n in numbers)
        assert not any(m in text for m in emails)
        assert not any(n in text for n in names)


def test_risk_category_bands() -> None:
    assert [risk_category(s) for s in (8, 14, 15, 20, 21, 27, 28, 33, 34, 40)] == [
        "CONSERVATIVE",
        "CONSERVATIVE",
        "MODERATELY_CONSERVATIVE",
        "MODERATELY_CONSERVATIVE",
        "MODERATE",
        "MODERATE",
        "MODERATELY_AGGRESSIVE",
        "MODERATELY_AGGRESSIVE",
        "AGGRESSIVE",
        "AGGRESSIVE",
    ]


def test_fixtures_cover_eight_scenarios(tmp_path: Path) -> None:
    paths = write_fixtures(tmp_path)
    assert len(paths) == 8
    for p in paths:
        fx = json.loads(p.read_text())
        assert fx["events"][-1]["type"] == "transfer"
        assert fx["expected"]["band"] in ("ALLOW", "STEP_UP", "HOLD", "BLOCK")
        assert fx["expected"]["reason_codes_any"]
    assert len({f["id"] for f in FIXTURES}) == 8


def test_cli_small(tmp_path: Path) -> None:
    assert (
        main(["--small", "--out", str(tmp_path / "out"), "--fixtures", str(tmp_path / "fx")]) == 0
    )
    manifest = json.loads((tmp_path / "out" / "manifest.json").read_text())
    assert manifest["fraud_transfers"] > 0
    assert (tmp_path / "out" / "transactions.parquet").exists()
