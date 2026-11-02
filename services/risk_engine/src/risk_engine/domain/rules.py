"""Rules DSL (SPEC 13.3): safe JSON evaluation — no `eval`, every feature checked against the
registry, every operator from a closed set."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pbip_common.errors import ValidationFailed
from pbip_features.registry import FEATURES, FeatureKind

OPS = {">", ">=", "<", "<=", "==", "!=", "in", "not_in", "between"}
NUMERIC_OPS = {">", ">=", "<", "<=", "between"}
MAX_DEPTH = 6
MAX_NODES = 40


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    rule_key: str
    name: str
    condition: dict[str, Any]
    score_weight: int = 0
    is_hard_floor: bool = False
    floor_band: str | None = None
    version: int = 1


def validate(cond: Any, depth: int = 0, counter: list[int] | None = None) -> None:
    """Raise ValidationFailed unless `cond` is a well-formed condition over known features."""
    counter = counter if counter is not None else [0]
    counter[0] += 1
    if counter[0] > MAX_NODES or depth > MAX_DEPTH:
        raise ValidationFailed("condition is too complex")
    if not isinstance(cond, dict) or len(cond) == 0:
        raise ValidationFailed("condition must be a non-empty object")
    if set(cond) <= {"all", "any"} and len(cond) == 1:
        items = next(iter(cond.values()))
        if not isinstance(items, list) or not items:
            raise ValidationFailed("all/any need a non-empty list")
        for c in items:
            validate(c, depth + 1, counter)
        return
    if set(cond) == {"not"}:
        validate(cond["not"], depth + 1, counter)
        return
    if set(cond) != {"feature", "op", "value"}:
        raise ValidationFailed("a leaf needs exactly feature, op and value")
    spec = FEATURES.get(cond["feature"])
    if spec is None:
        raise ValidationFailed(f"unknown feature {cond['feature']!r}")
    op, value = cond["op"], cond["value"]
    if op not in OPS:
        raise ValidationFailed(f"unknown operator {op!r}")
    if spec.kind is FeatureKind.NUMBER:
        if op in ("in", "not_in"):
            raise ValidationFailed("in/not_in are for categories")
        if op == "between":
            ok = (
                isinstance(value, list)
                and len(value) == 2
                and all(_is_number(v) for v in value)
                and value[0] <= value[1]
            )
        else:
            ok = _is_number(value)
        if not ok:
            raise ValidationFailed(f"{cond['feature']} needs a numeric value")
    elif spec.kind is FeatureKind.BOOL:
        if op not in ("==", "!=") or not isinstance(value, bool):
            raise ValidationFailed(f"{cond['feature']} compares with true/false using == or !=")
    else:
        if op in NUMERIC_OPS:
            raise ValidationFailed(f"{cond['feature']} is a category")
        values = value if op in ("in", "not_in") else [value]
        if not isinstance(values, list) or any(v not in spec.categories for v in values):
            raise ValidationFailed(f"{cond['feature']} must be one of {list(spec.categories)}")


def _is_number(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def evaluate(cond: dict[str, Any], features: dict[str, Any]) -> bool:
    if "all" in cond:
        return all(evaluate(c, features) for c in cond["all"])
    if "any" in cond:
        return any(evaluate(c, features) for c in cond["any"])
    if "not" in cond:
        return not evaluate(cond["not"], features)
    x, op, v = features.get(cond["feature"]), cond["op"], cond["value"]
    if x is None:
        return False
    match op:
        case ">":
            return bool(x > v)
        case ">=":
            return bool(x >= v)
        case "<":
            return bool(x < v)
        case "<=":
            return bool(x <= v)
        case "==":
            return bool(x == v)
        case "!=":
            return bool(x != v)
        case "in":
            return x in v
        case "not_in":
            return x not in v
        case "between":
            return bool(v[0] <= x <= v[1])
    return False


def feat(name: str, op: str, value: Any) -> dict[str, Any]:
    return {"feature": name, "op": op, "value": value}


# SPEC 13.3 seed rules (R005 intentionally unused — ADR 0004 #6).
SEED_RULES: list[dict[str, Any]] = [
    {
        "rule_key": "R001",
        "name": "Amount far above usual",
        "score_weight": 300,
        "condition": feat("amount_to_p95_90d_ratio", ">", 5),
    },
    {
        "rule_key": "R002",
        "name": "Failed logins before payment",
        "score_weight": 250,
        "condition": feat("failed_logins_30m", ">=", 3),
    },
    {
        "rule_key": "R003",
        "name": "New device + first payment to payee",
        "score_weight": 250,
        "condition": {
            "all": [
                feat("new_device_24h", "==", True),
                feat("is_first_transfer_to_payee", "==", True),
            ]
        },
    },
    {
        "rule_key": "R004",
        "name": "Rapid consecutive transfers",
        "score_weight": 300,
        "condition": feat("txn_count_10m", ">=", 5),
    },
    {
        "rule_key": "R006",
        "name": "New payee and high amount",
        "score_weight": 250,
        "condition": {
            "all": [
                feat("is_first_transfer_to_payee", "==", True),
                feat("amount_minor", ">=", 50_000_00),
            ]
        },
    },
    {
        "rule_key": "R007",
        "name": "Payee reported by other customers",
        "is_hard_floor": True,
        "floor_band": "HOLD",
        "condition": feat("payee_reputation_reports", ">=", 2),
    },
    {
        "rule_key": "R008",
        "name": "Account draining",
        "score_weight": 400,
        "condition": feat("balance_drain_ratio_60m", ">", 0.8),
    },
    {
        "rule_key": "R009",
        "name": "Name mismatch and amount",
        "score_weight": 200,
        "condition": {
            "all": [
                feat("payee_name_check_result", "==", "NO_MATCH"),
                feat("amount_minor", ">=", 10_000_00),
            ]
        },
    },
    {
        "rule_key": "R010",
        "name": "Scam questionnaire answered yes",
        "is_hard_floor": True,
        "floor_band": "HOLD",
        "condition": feat("questionnaire_flag", "==", True),
    },
    {
        "rule_key": "R011",
        "name": "New city at night, large amount",
        "score_weight": 250,
        "condition": {
            "all": [
                feat("new_city_24h", "==", True),
                feat("is_night", "==", True),
                feat("amount_to_p95_90d_ratio", ">", 3),
            ]
        },
    },
]

# Added after the first realistic model (ADR 0008): SPEC trigger 3 "new device or location"
# had no rule for a new device on its own. Shipped as ruleset v2 (migration 0003).
ADDITIONAL_RULES: list[dict[str, Any]] = [
    {
        "rule_key": "R012",
        "name": "New device and meaningful amount",
        "score_weight": 300,
        "condition": {
            "all": [feat("new_device_24h", "==", True), feat("amount_minor", ">=", 10_000_00)]
        },
    },
]
DEFAULT_RULES: list[dict[str, Any]] = SEED_RULES + ADDITIONAL_RULES
