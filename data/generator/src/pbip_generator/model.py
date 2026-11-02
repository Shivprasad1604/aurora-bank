"""Intermediate structures used while generating."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np


def det_uuid7(rng: np.random.Generator, ts: datetime) -> str:
    """A UUIDv7-shaped id derived from `ts` and the seeded RNG, so output is reproducible."""
    ms = int(ts.timestamp() * 1000) & 0xFFFF_FFFF_FFFF
    rand_a = int(rng.integers(0, 1 << 12))
    rand_b = int(rng.integers(0, 1 << 62, dtype=np.uint64))
    value = (ms << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    return str(uuid.UUID(int=value))


@dataclass
class Customer:
    customer_id: str
    username: str
    first_name: str
    last_name: str
    persona: str
    dob: str
    age: int
    city: str
    city_tier: int
    lat: float
    lon: float
    employment_type: str
    monthly_income_minor: int
    income_band: str
    age_band: str
    tier: str
    joined_at: datetime
    email: str
    phone: str
    salary_day: int
    login_hours: tuple[int, int]
    devices: list[str]
    primary_account: str = ""
    savings_account: str | None = None
    payees: list[str] = field(default_factory=list)
    typical_payee_amounts: list[int] = field(default_factory=list)

    @property
    def display_name(self) -> str:
        return f"{self.first_name} {self.last_name}"


@dataclass
class Account:
    account_id: str
    customer_id: str
    account_number: str
    type: str
    opened_at: datetime
    opening_balance_minor: int
    nickname: str


@dataclass
class Payee:
    payee_id: str
    customer_id: str
    display_name: str
    holder_name: str
    account_number: str
    bank_code: str
    is_internal: bool
    internal_account_id: str | None
    name_check_result: str
    name_check_score: int
    created_at: datetime
    purpose: str  # FAMILY | RENT | FRIEND | BUSINESS | FRAUD
    no_match_acknowledged: bool = False


@dataclass(order=True)
class Intent:
    """A planned event, applied in global time order so balances stay consistent."""

    ts: datetime
    seq: int
    kind: str = field(compare=False)  # TXN | TRANSFER | LOGIN | LOGIN_FAILED | PASSWORD | PAYEE_ADD
    customer_id: str = field(compare=False)
    data: dict[str, Any] = field(compare=False, default_factory=dict)
