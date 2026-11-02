import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pbip_common.errors import ValidationFailed
from pbip_features import InMemoryStore, compute_features
from pbip_features.replay import FIXTURE_ACCOUNT, replay_fixture
from risk_engine.domain.rules import DEFAULT_RULES, SEED_RULES, Rule, evaluate, feat, validate
from risk_engine.domain.scoring import band_for, combine, reasons, run_rules

FIXTURES = sorted(
    (Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "fraud_scenarios").glob("*.json")
)
RULES = [Rule(id=r["rule_key"], **r) for r in DEFAULT_RULES]


def test_seed_rules_are_valid() -> None:
    for r in SEED_RULES:
        validate(r["condition"])
    assert [r["rule_key"] for r in SEED_RULES] == [
        "R001",
        "R002",
        "R003",
        "R004",
        "R006",
        "R007",
        "R008",
        "R009",
        "R010",
        "R011",
    ]


@pytest.mark.parametrize(
    "cond",
    [
        {"feature": "nope", "op": ">", "value": 1},
        {"feature": "txn_count_10m", "op": "~", "value": 1},
        {"feature": "txn_count_10m", "op": ">", "value": "5"},
        {"feature": "txn_count_10m", "op": ">", "value": True},
        {"feature": "is_night", "op": ">", "value": 1},
        {"feature": "transfer_type", "op": "in", "value": ["WIRE"]},
        {"feature": "amount_minor", "op": "between", "value": [5, 1]},
        {"all": []},
        {"all": [{"feature": "is_night", "op": "==", "value": True}], "extra": 1},
        {"feature": "__import__('os')", "op": "==", "value": 1},
        {
            "not": {
                "not": {
                    "not": {
                        "not": {
                            "not": {
                                "not": {"not": {"feature": "is_night", "op": "==", "value": True}}
                            }
                        }
                    }
                }
            }
        },
    ],
)
def test_invalid_conditions_rejected(cond: dict[str, Any]) -> None:
    with pytest.raises(ValidationFailed):
        validate(cond)


def test_evaluate_ops() -> None:
    f = {"amount_minor": 500, "transfer_type": "EXTERNAL", "is_night": False}
    assert evaluate(feat("amount_minor", "between", [100, 500]), f)
    assert evaluate(feat("transfer_type", "in", ["EXTERNAL", "INTERNAL"]), f)
    assert evaluate(feat("transfer_type", "not_in", ["OWN"]), f)
    assert evaluate({"not": feat("is_night", "==", True)}, f)
    assert evaluate({"any": [feat("amount_minor", "<", 1), feat("amount_minor", ">=", 500)]}, f)
    assert not evaluate(feat("txn_count_10m", ">", 0), f)  # missing feature never fires


@given(
    st.integers(0, 1000),
    st.sampled_from([None, "STEP_UP", "HOLD", "BLOCK"]),
    st.one_of(st.none(), st.integers(0, 1000)),
)
def test_combine_respects_floor_and_bounds(rule: int, floor: str | None, ml: int | None) -> None:
    s = combine(rule, floor, ml)
    assert 0 <= s <= 1000
    if floor:
        assert ["ALLOW", "STEP_UP", "HOLD", "BLOCK"].index(band_for(s)) >= [
            "ALLOW",
            "STEP_UP",
            "HOLD",
            "BLOCK",
        ].index(floor)


@pytest.mark.ac("UC09-AC1")
@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
async def test_fixture_rules_band_and_trigger_reason(path: Path) -> None:
    fx = json.loads(path.read_text(encoding="utf-8"))
    store = InMemoryStore()
    ctx = await replay_fixture(store, fx)
    state = await store.load("fixture-customer", FIXTURE_ACCOUNT, ctx.payee_id, ctx.at)
    features = compute_features(state, ctx)
    result = run_rules(RULES, features)
    score = combine(result.rule_score, result.floor_band, None)
    assert band_for(score) == fx["expected"]["rules_band"], (features, result)
    codes = [r["code"] for r in reasons(result, features)]
    assert set(codes) & set(fx["expected"]["reason_codes_any"]), codes
    assert len(fixtures_checked := FIXTURES) == 8, fixtures_checked
