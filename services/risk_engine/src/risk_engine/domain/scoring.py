"""Score combination, bands and plain-language reasons (SPEC 13.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from risk_engine.domain.rules import Rule, evaluate

BANDS = ("ALLOW", "STEP_UP", "HOLD", "BLOCK")
FLOOR_SCORE = {"STEP_UP": 300, "HOLD": 600, "BLOCK": 850}


def band_for(score: int) -> str:
    if score >= 850:
        return "BLOCK"
    if score >= 600:
        return "HOLD"
    if score >= 300:
        return "STEP_UP"
    return "ALLOW"


def max_band(bands: list[str]) -> str | None:
    if not bands:
        return None
    return max(bands, key=BANDS.index)


@dataclass
class RuleResult:
    rule_score: int
    floor_band: str | None
    fired: list[Rule] = field(default_factory=list)


def run_rules(rules: list[Rule], features: dict[str, Any]) -> RuleResult:
    fired = [r for r in rules if evaluate(r.condition, features)]
    score = min(1000, sum(r.score_weight for r in fired if not r.is_hard_floor))
    floor = max_band([r.floor_band for r in fired if r.is_hard_floor and r.floor_band])
    return RuleResult(score, floor, fired)


RULES_ONLY_CAP = 599  # rules alone may require STEP_UP/HOLD, never BLOCK (ADR 0007)


def combine(rule_score: int, floor_band: str | None, ml_score: int | None) -> int:
    """SPEC 13.2 blend `max(floor, round(0.4·rule + 0.6·ml))`, with one safeguard (ADR 0007):
    the model may raise a decision but never pull it below what the rules alone require
    (capped at 599, so BLOCK still needs the model or a hard floor to agree)."""
    if ml_score is None:
        return max(FLOOR_SCORE.get(floor_band or "", 0), min(1000, rule_score))
    blended = round(0.4 * rule_score + 0.6 * ml_score)
    return max(
        FLOOR_SCORE.get(floor_band or "", 0), min(1000, blended), min(rule_score, RULES_ONLY_CAP)
    )


def _rule_text(rule: Rule, f: dict[str, Any]) -> str:
    texts = {
        "R001": f"Amount is {f.get('amount_to_p95_90d_ratio', 0):.1f}× larger than your usual "
        "payments",
        "R002": f"{f.get('failed_logins_30m', 0)} failed sign-in attempts in the last 30 minutes",
        "R003": "First payment to this payee from a device we haven't seen before",
        "R004": f"{f.get('txn_count_10m', 0)} payments in the last 10 minutes",
        "R006": "First payment to a new payee for a large amount",
        "R007": "The receiving account has been reported by other customers",
        "R008": f"This would move {round(100 * f.get('balance_drain_ratio_60m', 0))}% of your "
        "balance within an hour",
        "R009": "The payee's name did not match the account holder",
        "R010": "Your answers to our safety questions suggest a possible scam",
        "R011": "A large payment from a new location at night",
        "R012": "A sizeable payment from a device we haven't seen before",
    }
    return texts.get(rule.rule_key, rule.name)


SIGNALS: list[tuple[str, str, Any]] = [
    (
        "NEW_DEVICE",
        "Payment from a device we haven't seen before",
        lambda f: f.get("new_device_24h"),
    ),
    ("NEW_CITY", "Payment from a new location", lambda f: f.get("new_city_24h")),
    ("NIGHT", "Payment at an unusual hour", lambda f: f.get("is_night")),
    ("NEW_PAYEE", "First payment to this payee", lambda f: f.get("is_first_transfer_to_payee")),
    (
        "RECENT_PASSWORD_CHANGE",
        "Your password was changed recently",
        lambda f: f.get("hours_since_password_change", 9999) < 24,
    ),
]


def reasons(
    result: RuleResult,
    features: dict[str, Any],
    ml_contributions: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Top 3: hard floors first, then fired rules by weight, then ML factors, then signals."""
    out: list[dict[str, Any]] = []
    for r in sorted(result.fired, key=lambda r: (not r.is_hard_floor, -r.score_weight)):
        out.append(
            {
                "code": r.rule_key,
                "text": _rule_text(r, features),
                "contribution": float(r.score_weight or 1000),
            }
        )
    for m in ml_contributions or []:
        out.append(m)
    seen = {o["code"] for o in out}
    for code, text, test in SIGNALS:
        if code not in seen and test(features):
            out.append({"code": code, "text": text, "contribution": 0.0})
    return out[:3]
