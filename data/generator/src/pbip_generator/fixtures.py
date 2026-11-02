"""Replayable fraud-scenario fixtures for UC09-AC1 and the demo.

Each fixture is a self-contained timeline: a customer baseline (history that seeds the
online features), payees, and events relative to `at` (the moment the final transfer is
scored). Expected outcomes:
- `rules_band`: band from the seed ruleset alone (Phase 3, no ML model loaded);
- `band`: band from the full engine (Phase 4, rules + champion model);
- `reason_codes_any`: at least one must appear in the top-3 reasons and names the trigger.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

DAY = 86_400


def _history(amounts: list[int], payee: str = "P_family") -> list[dict[str, Any]]:
    """Normal past transfers spread over the previous 80 days (establishes the 90-day p95)."""
    n = len(amounts)
    return [
        {
            "type": "transfer",
            "offset_s": -DAY * (80 - i * (75 // max(n, 1))),
            "payee": payee,
            "amount_minor": a,
            "transfer_type": "EXTERNAL",
        }
        for i, a in enumerate(amounts)
    ]


def _base(city: str = "Pune", balance: int = 2_10_000_00) -> dict[str, Any]:
    return {
        "tenure_days": 900,
        "usual_city": city,
        "usual_login_hour": 15,
        "known_devices": ["dev-home-phone"],
        "known_cities": [city],
        "balance_minor": balance,
        "hours_since_password_change": 9999,
    }


NORMAL = [
    12_000_00,
    15_000_00,
    8_000_00,
    20_000_00,
    10_000_00,
    18_000_00,
    9_000_00,
    14_000_00,
    11_000_00,
    16_000_00,
    13_000_00,
    20_000_00,
]  # p95 = ₹20,000

FIXTURES: list[dict[str, Any]] = [
    {
        "id": "S1_account_takeover",
        "trigger": "multiple login failures before payment; account draining",
        "at": "2026-10-20T10:00:00Z",
        "customer": _base(),
        "payees": {
            "P_family": {"age_hours": 4000, "name_check": "MATCH", "reports": 0},
            "P_attacker": {
                "age_hours": 0.1,
                "name_check": "MATCH",
                "reports": 0,
                "added_offset_s": -480,
            },
        },
        "history": _history(NORMAL),
        "events": [
            *[
                {
                    "type": "login_failed",
                    "offset_s": -1500 + 40 * i,
                    "device": "dev-unknown-1",
                    "city": "Kolkata",
                }
                for i in range(4)
            ],
            {
                "type": "login_succeeded",
                "offset_s": -840,
                "device": "dev-unknown-1",
                "city": "Kolkata",
            },
            {"type": "password_changed", "offset_s": -660, "device": "dev-unknown-1"},
            {"type": "payee_added", "offset_s": -480, "payee": "P_attacker"},
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_attacker",
                "amount_minor": 1_95_000_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-unknown-1",
                "city": "Kolkata",
                "questionnaire_flag": False,
            },
        ],
        "expected": {
            "rules_band": "BLOCK",
            "band": "BLOCK",
            "reason_codes_any": ["R002", "R008"],
            "label": "FRAUD_ATO",
        },
    },
    {
        "id": "S2_safe_account_scam",
        "trigger": "new payee and high amount",
        "at": "2026-10-21T06:30:00Z",
        "customer": _base("Kochi", 5_00_000_00),  # large balance: not a drain
        "payees": {
            "P_family": {"age_hours": 4000, "name_check": "MATCH", "reports": 0},
            "P_safe": {
                "age_hours": 0.3,
                "name_check": "NO_MATCH",
                "reports": 0,
                "added_offset_s": -1200,
            },
        },
        "history": _history(NORMAL),
        "events": [
            {
                "type": "login_succeeded",
                "offset_s": -1500,
                "device": "dev-home-phone",
                "city": "Kochi",
            },
            {"type": "payee_added", "offset_s": -1200, "payee": "P_safe"},
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_safe",
                "amount_minor": 1_80_000_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-home-phone",
                "city": "Kochi",
                "questionnaire_flag": True,
            },
        ],
        "expected": {
            "rules_band": "HOLD",
            "band": "BLOCK",  # ADR 0007: NO_MATCH, 9x amount, scam answers
            "reason_codes_any": ["R006", "R009", "R010"],
            "label": "SCAM_APP",
        },
    },
    {
        "id": "S3_mule_payee",
        "trigger": "payee reported by other customers",
        "at": "2026-10-22T08:00:00Z",
        "customer": _base("Jaipur"),
        "payees": {
            "P_family": {"age_hours": 4000, "name_check": "MATCH", "reports": 0},
            "P_mule": {
                "age_hours": 5,
                "name_check": "MATCH",
                "reports": 3,
                "added_offset_s": -18000,
            },
        },
        "history": _history(NORMAL),
        "events": [
            {
                "type": "login_succeeded",
                "offset_s": -300,
                "device": "dev-home-phone",
                "city": "Jaipur",
            },
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_mule",
                "amount_minor": 40_000_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-home-phone",
                "city": "Jaipur",
                "questionnaire_flag": False,
            },
        ],
        "expected": {
            "rules_band": "HOLD",
            "band": "HOLD",
            "reason_codes_any": ["R007"],
            "label": "SCAM_APP",
        },
    },
    {
        "id": "S4_rapid_fire",
        "trigger": "rapid consecutive transfers",
        "at": "2026-10-23T09:00:00Z",
        "customer": _base("Bengaluru", 3_00_000_00),
        "payees": {"P_family": {"age_hours": 4000, "name_check": "MATCH", "reports": 0}},
        "history": _history(NORMAL),
        "events": [
            {
                "type": "login_succeeded",
                "offset_s": -500,
                "device": "dev-home-phone",
                "city": "Bengaluru",
            },
            *[
                {
                    "type": "transfer",
                    "offset_s": -420 + 70 * i,
                    "payee": "P_family",
                    "amount_minor": 4_000_00 + i * 500_00,
                    "transfer_type": "EXTERNAL",
                    "device": "dev-home-phone",
                    "city": "Bengaluru",
                    "questionnaire_flag": False,
                }
                for i in range(5)
            ],
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_family",
                "amount_minor": 7_500_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-home-phone",
                "city": "Bengaluru",
                "questionnaire_flag": False,
            },
        ],
        "expected": {
            "rules_band": "STEP_UP",
            "band": "STEP_UP",
            "reason_codes_any": ["R004"],
            "label": "FRAUD_ATO",
        },
    },
    {
        "id": "S5_slow_burn_scam",
        "trigger": "large amount vs 90-day p95",
        "at": "2026-10-24T07:00:00Z",
        "customer": _base("Indore"),
        "payees": {
            "P_family": {"age_hours": 4000, "name_check": "MATCH", "reports": 0},
            "P_romance": {"age_hours": 480, "name_check": "CLOSE_MATCH", "reports": 0},
        },
        "history": [
            *_history(NORMAL[:8]),
            *[
                {
                    "type": "transfer",
                    "offset_s": -DAY * d,
                    "payee": "P_romance",
                    "amount_minor": a,
                    "transfer_type": "EXTERNAL",
                }
                for d, a in [(18, 5_000_00), (13, 9_000_00), (8, 16_000_00), (3, 30_000_00)]
            ],
        ],
        "events": [
            {
                "type": "login_succeeded",
                "offset_s": -240,
                "device": "dev-home-phone",
                "city": "Indore",
            },
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_romance",
                "amount_minor": 1_60_000_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-home-phone",
                "city": "Indore",
                "questionnaire_flag": False,
            },
        ],
        "expected": {
            "rules_band": "STEP_UP",
            "band": "STEP_UP",
            "reason_codes_any": ["R001"],
            "label": "SCAM_APP",
        },
    },
    {
        "id": "S6_large_existing_unusual_hour",
        "trigger": "new device or location (unusual hour, new city)",
        "at": "2026-10-25T20:40:00Z",  # 02:10 IST
        "customer": _base("Chennai"),
        "payees": {"P_family": {"age_hours": 4000, "name_check": "MATCH", "reports": 0}},
        "history": _history(NORMAL),
        "events": [
            {
                "type": "login_succeeded",
                "offset_s": -360,
                "device": "dev-home-phone",
                "city": "Guwahati",
            },
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_family",
                "amount_minor": 1_20_000_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-home-phone",
                "city": "Guwahati",
                "questionnaire_flag": False,
            },
        ],
        "expected": {
            "rules_band": "STEP_UP",
            "band": "HOLD",  # ADR 0007: 6x amount, new city at 02:10
            "reason_codes_any": ["R011"],
            "label": "FRAUD_ATO",
        },
    },
    {
        "id": "S7_night_drain_after_password_change",
        "trigger": "account draining after password change",
        "at": "2026-10-26T19:50:00Z",  # 01:20 IST
        "customer": _base("Hyderabad", 1_00_000_00),
        "payees": {
            "P_family": {"age_hours": 4000, "name_check": "MATCH", "reports": 0},
            "P_new": {
                "age_hours": 0.15,
                "name_check": "MATCH",
                "reports": 0,
                "added_offset_s": -600,
            },
        },
        "history": _history(NORMAL),
        "events": [
            {
                "type": "login_succeeded",
                "offset_s": -1800,
                "device": "dev-unknown-7",
                "city": "Hyderabad",
            },
            {"type": "password_changed", "offset_s": -1500, "device": "dev-unknown-7"},
            {"type": "payee_added", "offset_s": -600, "payee": "P_new"},
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_new",
                "amount_minor": 90_000_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-unknown-7",
                "city": "Hyderabad",
                "questionnaire_flag": False,
            },
        ],
        "expected": {
            "rules_band": "BLOCK",
            "band": "BLOCK",
            "reason_codes_any": ["R008"],
            "label": "FRAUD_ATO",
        },
    },
    {
        "id": "S8_subtle_new_device",
        "trigger": "new device (ML: unusual behaviour)",
        "at": "2026-10-27T09:30:00Z",
        "customer": _base("Lucknow"),
        "payees": {"P_family": {"age_hours": 400, "name_check": "MATCH", "reports": 0}},
        "history": _history(NORMAL),
        "events": [
            {
                "type": "login_succeeded",
                "offset_s": -300,
                "device": "dev-unknown-9",
                "city": "Lucknow",
            },
            {
                "type": "transfer",
                "offset_s": 0,
                "payee": "P_family",
                "amount_minor": 17_000_00,
                "transfer_type": "EXTERNAL",
                "device": "dev-unknown-9",
                "city": "Lucknow",
                "questionnaire_flag": False,
            },
        ],
        "expected": {
            "rules_band": "STEP_UP",  # R012 (ADR 0008)
            "band": "STEP_UP",
            "reason_codes_any": ["R012", "NEW_DEVICE"],
            "label": "FRAUD_ATO",
        },
    },
]


def write_fixtures(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for fx in FIXTURES:
        path = out_dir / f"{fx['id']}.json"
        path.write_text(json.dumps(fx, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        paths.append(path)
    return paths
