"""Fraud scenario injection (SPEC 19). Labels: ATO-style → FRAUD_ATO, scams → SCAM_APP."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import numpy as np

from pbip_generator import config as C  # noqa: N812

if TYPE_CHECKING:
    from pbip_generator.core import Generator
    from pbip_generator.model import Customer

# scenario → (share of incidents, label, expected fraud transfers per incident)
SCENARIOS: dict[str, tuple[float, str, float]] = {
    "account_takeover": (0.20, "FRAUD_ATO", 1.3),
    "safe_account_scam": (0.20, "SCAM_APP", 1.3),
    "mule_payee": (0.14, "SCAM_APP", 1.0),
    "rapid_fire": (0.08, "FRAUD_ATO", 6.0),
    "slow_burn": (0.08, "SCAM_APP", 5.0),
    "large_existing_unusual_hour": (0.10, "FRAUD_ATO", 1.0),
    "night_drain_after_password_change": (0.08, "FRAUD_ATO", 1.0),
    "subtle_new_device": (0.12, "FRAUD_ATO", 1.0),
}
FRAUD_RATE = 0.017  # planned; ~10% of planned fraud fails on balance, landing near 1.5%
N_MULES = 15


def _p95(cust: Customer) -> int:
    amounts = sorted(cust.typical_payee_amounts) or [cust.monthly_income_minor // 10]
    return amounts[min(len(amounts) - 1, math.ceil(0.95 * len(amounts)) - 1)]


def inject_fraud(g: Generator) -> None:
    rng = g.rng
    n_payee_transfers = sum(1 for it in g.intents if it.kind == "TRANSFER" and it.data["payee_id"])
    target = max(8, round(n_payee_transfers * FRAUD_RATE))
    mean_per_incident = sum(s * k for s, _, k in SCENARIOS.values())
    incidents = max(len(SCENARIOS), round(target / mean_per_incident))

    for _ in range(N_MULES):
        holder = g.random_person_name()
        bank, number = g.external_account(holder, mule=True)
        g.mules.append((bank, number, holder))

    victims = [c for c in g.customers if c.username not in C.DEMO_FRAUD_EXCLUDED]
    names = list(SCENARIOS)
    shares = np.array([SCENARIOS[n][0] for n in names])
    shares = shares / shares.sum()
    # Guarantee every scenario appears at least once (small datasets), then sample the rest.
    plan = names + [
        names[int(rng.choice(len(names), p=shares))] for _ in range(incidents - len(names))
    ]
    window = (g.end - g.start).total_seconds()
    for scenario in plan:
        cust = victims[int(rng.integers(len(victims)))]
        # Leave 3 weeks of history before the incident so 90-day baselines are meaningful.
        offset = rng.uniform(min(21 * 86400, window * 0.3), window - 3 * 86400)
        ts = g.start + timedelta(seconds=float(offset))
        SCENARIO_FUNCS[scenario](g, cust, ts)


def _fraud(scenario: str, subtle: bool = False) -> dict[str, Any]:
    return {"scenario": scenario, "label": SCENARIOS[scenario][1], "subtle": subtle}


def _fraud_city(g: Generator) -> str:
    return C.FRAUD_CITIES[int(g.rng.integers(len(C.FRAUD_CITIES)))][0]


def _new_device(g: Generator, ts: Any) -> str:
    return f"dev-{g.uid(ts)[-12:]}"


def account_takeover(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    subtle = rng.random() < 0.15
    dev, city = _new_device(g, ts), (cust.city if subtle else _fraud_city(g))
    g.plan_login(
        cust,
        ts - timedelta(minutes=14),
        device=dev,
        city=city,
        failed_before=1 if subtle else int(rng.integers(3, 7)),
    )
    if not subtle:
        g.add_intent(ts - timedelta(minutes=11), "PASSWORD", cust.customer_id, device=dev)
    payee = g.add_payee(cust, ts - timedelta(minutes=8), "FRAUD")
    g.intents[-1].data.update(device=dev, city=city)
    frac = rng.uniform(0.4, 0.6) if subtle else rng.uniform(0.85, 0.97)
    g.plan_transfer(
        cust,
        payee,
        ts,
        0,
        "Payment",
        device=dev,
        city=city,
        amount_frac=frac,
        fraud=_fraud("account_takeover", subtle),
        login=False,
    )
    if not subtle and rng.random() < 0.3:
        g.plan_transfer(
            cust,
            payee,
            ts + timedelta(minutes=3),
            0,
            "Payment",
            device=dev,
            city=city,
            amount_frac=0.9,
            fraud=_fraud("account_takeover"),
            login=False,
        )


def safe_account_scam(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    result = "NO_MATCH" if rng.random() < 0.7 else "CLOSE_MATCH"
    holder = g.random_person_name()
    typed = "Aurora Safe Account" if result == "NO_MATCH" else holder.split(" ")[0]
    bank, number = g.external_account(holder)
    payee = g.add_payee(
        cust,
        ts - timedelta(minutes=int(rng.integers(10, 40))),
        "FRAUD",
        holder=holder,
        bank=bank,
        number=number,
        typed=typed,
        result=result,
        score=int(rng.integers(20, 69)) if result == "NO_MATCH" else int(rng.integers(70, 89)),
    )
    amount = max(50_000_00, _p95(cust) * int(rng.integers(4, 11)))
    q = rng.random() < 0.6
    g.plan_transfer(
        cust,
        payee,
        ts,
        min(amount, 1_95_000_00),
        "Safe account transfer",
        questionnaire=q,
        fraud=_fraud("safe_account_scam"),
    )
    if rng.random() < 0.3:
        g.plan_transfer(
            cust,
            payee,
            ts + timedelta(minutes=35),
            0,
            "Safe account transfer",
            amount_frac=0.8,
            questionnaire=q,
            fraud=_fraud("safe_account_scam"),
        )


def mule_payee(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    bank, number, holder = g.mules[int(rng.integers(len(g.mules)))]
    typed, result, score = g.name_check(holder)
    payee = g.add_payee(
        cust,
        ts - timedelta(hours=float(rng.uniform(1, 30))),
        "FRAUD",
        holder=holder,
        bank=bank,
        number=number,
        typed=typed,
        result=result,
        score=score,
    )
    amount = int(rng.integers(10_000, 60_000)) * 100
    g.plan_transfer(cust, payee, ts, amount, "Investment deposit", fraud=_fraud("mule_payee"))


def rapid_fire(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    dev = _new_device(g, ts) if rng.random() < 0.6 else cust.devices[0]
    g.plan_login(cust, ts - timedelta(minutes=3), device=dev, city=cust.city, failed_before=0)
    payees = [
        g.add_payee(cust, ts - timedelta(minutes=2), "FRAUD")
        for _ in range(int(rng.integers(1, 3)))
    ]
    for k in range(int(rng.integers(5, 9))):
        p = payees[k % len(payees)]
        g.plan_transfer(
            cust,
            p,
            ts + timedelta(seconds=70 * k),
            int(rng.integers(2_000, 9_500)) * 100,
            "Payment",
            device=dev,
            fraud=_fraud("rapid_fire"),
            login=False,
        )


def slow_burn(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    start = ts - timedelta(days=float(rng.uniform(14, 30)))
    start = max(start, g.start + timedelta(days=1))
    payee = g.add_payee(cust, start, "FRAUD")
    steps = int(rng.integers(4, 7))
    amount = int(rng.integers(3_000, 8_000)) * 100
    for k in range(steps):
        when = start + (ts - start) * ((k + 1) / steps)
        g.plan_transfer(
            cust, payee, when, amount, "Crypto investment", fraud=_fraud("slow_burn", k == 0)
        )
        amount = int(amount * rng.uniform(1.5, 2.2)) // 100 * 100


def large_existing_unusual_hour(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    old = [
        g.payees[p]
        for p in cust.payees
        if g.payees[p].created_at < ts - timedelta(days=7) and g.payees[p].purpose != "FRAUD"
    ]
    if not old:
        return
    payee = old[int(rng.integers(len(old)))]
    night = (ts + timedelta(hours=5, minutes=30)).replace(hour=int(rng.integers(1, 4)))
    when = night - timedelta(hours=5, minutes=30)
    city = _fraud_city(g) if rng.random() < 0.5 else cust.city
    dev = _new_device(g, when) if rng.random() < 0.5 else cust.devices[0]
    amount = _p95(cust) * int(rng.integers(4, 9))
    g.plan_transfer(
        cust,
        payee,
        when,
        min(amount, 1_95_000_00),
        "Urgent",
        device=dev,
        city=city,
        fraud=_fraud("large_existing_unusual_hour"),
    )


def night_drain_after_password_change(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    local = (ts + timedelta(hours=5, minutes=30)).replace(
        hour=int(rng.integers(0, 3)), minute=int(rng.integers(0, 50))
    )
    when = local - timedelta(hours=5, minutes=30)
    dev = _new_device(g, when)
    g.plan_login(cust, when - timedelta(minutes=30), device=dev, city=cust.city, failed_before=0)
    g.add_intent(when - timedelta(minutes=25), "PASSWORD", cust.customer_id, device=dev)
    payee = g.add_payee(cust, when - timedelta(minutes=10), "FRAUD")
    g.intents[-1].data.update(device=dev)
    g.plan_transfer(
        cust,
        payee,
        when,
        0,
        "Transfer",
        device=dev,
        amount_frac=float(rng.uniform(0.85, 0.95)),
        fraud=_fraud("night_drain_after_password_change"),
        login=False,
    )


def subtle_new_device(g: Generator, cust: Customer, ts: Any) -> None:
    rng = g.rng
    old = [
        g.payees[p]
        for p in cust.payees
        if g.payees[p].created_at < ts - timedelta(days=7) and g.payees[p].purpose != "FRAUD"
    ]
    if not old:
        return
    payee = old[int(rng.integers(len(old)))]
    dev = _new_device(g, ts)
    amount = int(_p95(cust) * rng.uniform(0.5, 1.0)) // 100 * 100
    g.plan_transfer(
        cust,
        payee,
        ts,
        max(amount, 1_000_00),
        "Payment",
        device=dev,
        fraud=_fraud("subtle_new_device", True),
    )


SCENARIO_FUNCS = {
    "account_takeover": account_takeover,
    "safe_account_scam": safe_account_scam,
    "mule_payee": mule_payee,
    "rapid_fire": rapid_fire,
    "slow_burn": slow_burn,
    "large_existing_unusual_hour": large_existing_unusual_hour,
    "night_drain_after_password_change": night_drain_after_password_change,
    "subtle_new_device": subtle_new_device,
}
