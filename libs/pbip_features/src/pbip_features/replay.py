"""Replay a fraud-scenario fixture (tests/fixtures/fraud_scenarios/*.json) into a feature store
through the same update API the stream consumers use. Used by UC09-AC1 and the demo."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pbip_features.compute import DAY, TransferContext
from pbip_features.store import FeatureStore

FIXTURE_ACCOUNT = "fixture-account"


async def replay_fixture(
    store: FeatureStore, fx: dict[str, Any], cid: str = "fixture-customer"
) -> TransferContext:
    at = datetime.fromisoformat(fx["at"].replace("Z", "+00:00")).timestamp()
    c = fx["customer"]
    await store.set_customer(
        cid, at - c["tenure_days"] * DAY, c["usual_city"], c["usual_login_hour"]
    )
    long_ago = at - 200 * DAY
    for device in c["known_devices"]:
        await store.record_login(cid, long_ago, device, c["usual_city"], True)
    for city in c.get("known_cities", []):
        await store.record_login(cid, long_ago, None, city, True)
    await store.record_balance(cid, FIXTURE_ACCOUNT, c["balance_minor"])
    if c.get("hours_since_password_change", 9999) < 9999:
        await store.record_password_change(cid, at - c["hours_since_password_change"] * 3600)
    for key, p in fx["payees"].items():
        account_key = f"fixture:{key}"
        await store.record_payee(key, at - p["age_hours"] * 3600, p["name_check"], account_key)
        if p.get("reports"):
            await store.add_reputation_report(account_key, p["reports"])
    for i, h in enumerate(fx["history"]):
        await store.record_outgoing(cid, at + h["offset_s"], h["amount_minor"], h["payee"], f"h{i}")
    *before, final = fx["events"]
    for i, e in enumerate(before):
        ts = at + e["offset_s"]
        if e["type"] in ("login_failed", "login_succeeded"):
            await store.record_login(
                cid, ts, e.get("device"), e.get("city"), e["type"] == "login_succeeded"
            )
        elif e["type"] == "password_changed":
            await store.record_password_change(cid, ts)
        elif e["type"] == "transfer":
            await store.record_outgoing(cid, ts, e["amount_minor"], e["payee"], f"e{i}")
    assert final["type"] == "transfer"
    return TransferContext(
        at=at + final["offset_s"],
        amount_minor=final["amount_minor"],
        transfer_type=final["transfer_type"],
        payee_id=final["payee"],
        device_id=final.get("device"),
        city=final.get("city"),
        questionnaire_flag=final.get("questionnaire_flag", False),
    )
