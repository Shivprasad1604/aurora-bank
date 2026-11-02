"""Feature computation shared by the online scorer and offline training (SPEC 13.1, UC09-AC8).

Everything is a pure function of `CustomerState` (what we know about the customer just before
the event) and `TransferContext` (the event being scored). Times are Unix seconds (UTC).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

IST_OFFSET_S = 5.5 * 3600
DAY = 86_400.0
DEFAULT_P95_MINOR = 20_000_00  # baseline when a customer has < 3 past payments
NEVER_HOURS = 9999.0
NO_PAYEE_AGE_HOURS = 99_999.0

CITY_COORDS: dict[str, tuple[float, float]] = {
    "Mumbai": (19.08, 72.88),
    "Bengaluru": (12.97, 77.59),
    "Delhi": (28.61, 77.21),
    "Hyderabad": (17.39, 78.49),
    "Chennai": (13.08, 80.27),
    "Pune": (18.52, 73.86),
    "Jaipur": (26.91, 75.79),
    "Lucknow": (26.85, 80.95),
    "Indore": (22.72, 75.86),
    "Kochi": (9.93, 76.27),
    "Nagpur": (21.15, 79.09),
    "Coimbatore": (11.02, 76.96),
    "Mysuru": (12.30, 76.64),
    "Nashik": (20.00, 73.79),
    "Udaipur": (24.59, 73.71),
    "Thrissur": (10.53, 76.21),
    "Kolkata": (22.57, 88.36),
    "Guwahati": (26.14, 91.74),
    "Patna": (25.59, 85.14),
}


@dataclass
class PayeeInfo:
    created_at: float
    name_check: str = "NONE"
    reputation_reports: int = 0


@dataclass
class CustomerState:
    joined_at: float
    usual_city: str | None = None
    usual_hour: int = 14
    devices: dict[str, float] = field(default_factory=dict)  # device → first seen
    cities: dict[str, float] = field(default_factory=dict)  # city → first seen
    outgoing: list[tuple[float, int, str | None]] = field(default_factory=list)  # ts, amount, payee
    balance_minor: int = 0  # available balance of the source account before this payment
    failed_logins: list[float] = field(default_factory=list)
    password_changed_at: float | None = None
    last_device: str | None = None
    last_city: str | None = None
    payee: PayeeInfo | None = None


@dataclass(frozen=True)
class TransferContext:
    at: float
    amount_minor: int
    transfer_type: str
    payee_id: str | None = None
    device_id: str | None = None
    city: str | None = None
    questionnaire_flag: bool = False


def p95(values: list[int]) -> int:
    if len(values) < 3:
        return DEFAULT_P95_MINOR
    s = sorted(values)
    return s[min(len(s) - 1, math.ceil(0.95 * len(s)) - 1)]


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


def _ist_hour(ts: float) -> int:
    return int(((ts + IST_OFFSET_S) % DAY) // 3600)


def compute_features(state: CustomerState, ctx: TransferContext) -> dict[str, Any]:
    t, amount = ctx.at, ctx.amount_minor
    past = [(ts, a, p) for ts, a, p in state.outgoing if ts < t]

    def count(window: float) -> int:
        return sum(1 for ts, _, _ in past if ts >= t - window)

    recent_90d = [a for ts, a, _ in past if ts >= t - 90 * DAY]
    out_60m = sum(a for ts, a, _ in past if ts >= t - 3600)
    device = ctx.device_id or state.last_device
    city = ctx.city or state.last_city or state.usual_city
    dev_first = state.devices.get(device) if device else None
    city_first = state.cities.get(city) if city else None
    usual = CITY_COORDS.get(state.usual_city or "")
    here = CITY_COORDS.get(city or "")
    hour = _ist_hour(t)
    deviation = abs(hour - state.usual_hour)
    payee = state.payee
    return {
        "amount_minor": amount,
        "txn_count_10m": count(600),
        "txn_count_1h": count(3600),
        "txn_count_24h": count(DAY),
        "out_sum_24h_minor": sum(a for ts, a, _ in past if ts >= t - DAY),
        "amount_to_p95_90d_ratio": round(amount / max(1, p95(recent_90d)), 3),
        "amount_to_balance_ratio": round(amount / max(1, state.balance_minor), 3),
        "balance_drain_ratio_60m": round(
            (out_60m + amount) / max(1, state.balance_minor + out_60m), 3
        ),
        "payee_age_hours": round((t - payee.created_at) / 3600, 2) if payee else NO_PAYEE_AGE_HOURS,
        "is_first_transfer_to_payee": bool(ctx.payee_id)
        and not any(p == ctx.payee_id for _, _, p in past),
        "payee_name_check_result": payee.name_check if payee else "NONE",
        "payee_reputation_reports": payee.reputation_reports if payee else 0,
        "new_device_24h": bool(device) and (dev_first is None or dev_first > t - DAY),
        "new_city_24h": bool(city) and (city_first is None or city_first > t - DAY),
        "geo_distance_km_from_usual": round(haversine_km(usual, here), 1)
        if usual and here
        else 0.0,
        "failed_logins_30m": sum(1 for ts in state.failed_logins if t - 1800 <= ts <= t),
        "hours_since_password_change": round((t - state.password_changed_at) / 3600, 2)
        if state.password_changed_at is not None and state.password_changed_at <= t
        else NEVER_HOURS,
        "hour_of_day_deviation": min(deviation, 24 - deviation),
        "is_night": hour < 5,
        "customer_tenure_days": round((t - state.joined_at) / DAY, 1),
        "transfer_type": ctx.transfer_type,
        "questionnaire_flag": ctx.questionnaire_flag,
    }
