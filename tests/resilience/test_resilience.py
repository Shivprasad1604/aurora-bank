"""Resilience (SPEC §20/§22): scripted container stop/start against the running stack.

`make resilience` (stack up and seeded). Marked `live`, so `make test` skips it. Each test leaves
the stack as it found it (containers restarted, mock-network behaviour reset).

- risk_engine stopped → transfers continue under the fail-safe policy; once the engine is back,
  fail-safe payments are scored after the fact (no decision is lost).
- Redis restarted while an event is waiting → the outbox keeps it and drains it, and the
  consumers pick it up once Redis returns (no event is lost).
- receiving bank never answers → the transfer is reversed after 30 s and the money returned.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

pytestmark = pytest.mark.live
ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location(
    "live_transfers", ROOT / "tests/live/test_transfers_live.py"
)
assert _spec and _spec.loader
_live = importlib.util.module_from_spec(_spec)
sys.modules["live_transfers"] = _live
_spec.loader.exec_module(_live)
BFF: str = _live.BFF
NETWORK_DEFAULTS = {
    "reject_rate": 0.02,
    "timeout_rate": 0.01,
    "settle_delay_min_s": 2,
    "settle_delay_max_s": 15,
}


def sql(query: str) -> str:
    env = (ROOT / "infra/compose/.env").read_text("utf-8")
    user = next(
        (ln.split("=", 1)[1].strip() for ln in env.splitlines() if ln.startswith("POSTGRES_USER=")),
        "pbip_admin",
    )
    out = subprocess.run(
        ["docker", "exec", "pbip-postgres-1", "psql", "-U", user, "-d", "pbip", "-Atc", query],
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


def docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=True, capture_output=True)


def wait_for(what: str, fn: Callable[[], Any], timeout: float = 90) -> Any:
    deadline = time.time() + timeout
    last: Any = None
    while time.time() < deadline:
        try:
            last = fn()
            if last:
                return last
        except (httpx.HTTPError, subprocess.CalledProcessError, KeyError) as exc:
            last = exc
        time.sleep(1)
    raise AssertionError(f"timed out waiting for {what}; last: {last!r}")


def network(behaviour: dict[str, float]) -> None:
    r = httpx.post(
        "http://localhost:8001/mock-network/v1/admin/behaviour",
        headers={"Authorization": f"Bearer {_live._service_token()}"},
        json=behaviour,
    )
    r.raise_for_status()


@pytest.fixture
def customer() -> Iterator[tuple[httpx.Client, dict[str, str]]]:
    client, h = _live._session("asha.verma")
    try:
        yield client, h
    finally:
        client.close()


def pay(
    client: httpx.Client, h: dict[str, str], *, external: bool, amount_minor: int = 100_00
) -> dict[str, Any]:
    """Create and confirm a small transfer as the customer would (OTP from the dev inbox)."""
    accounts = client.get(f"{BFF}/api/accounts", headers=h).json()["items"]
    account = max(accounts, key=lambda a: a["available_balance"]["amount_minor"])
    payees = [
        p
        for p in client.get(f"{BFF}/api/payees", headers=h).json()["items"]
        if p["status"] == "ACTIVE" and p["is_internal"] is not external
    ]
    assert payees, f"asha.verma needs an active {'external' if external else 'internal'} payee"
    r = client.post(
        f"{BFF}/api/transfers",
        headers={**h, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "source_account_id": account["id"],
            "payee_id": payees[0]["id"],
            "amount": {"amount_minor": amount_minor, "currency": "INR"},
            "reference": "resilience",
        },
    )
    assert r.status_code == 201, r.text
    t = r.json()
    if t["next_action"] == "QUESTIONNAIRE":
        t = client.post(
            f"{BFF}/api/transfers/{t['id']}/questionnaire",
            headers=h,
            json={
                "asked_to_move_money": False,
                "contacted_unexpectedly": False,
                "promised_returns": False,
            },
        ).json()
    assert t["next_action"] == "OTP", t
    sent_at = time.time()

    def latest_code() -> str | None:
        items = client.get(f"{BFF}/api/dev/otp-inbox", headers=h).json()["items"]
        codes = sorted(
            (i for i in items if i["purpose"] == "TRANSFER_CONFIRM"),
            key=lambda i: str(i["at"]),
            reverse=True,
        )
        return str(codes[0]["code"]) if codes else None

    code = wait_for("transfer OTP", latest_code, 20)
    assert time.time() - sent_at < 20
    r = client.post(
        f"{BFF}/api/transfers/{t['id']}/confirm",
        headers={**h, "Idempotency-Key": str(uuid.uuid4())},
        json={"otp": code},
    )
    assert r.status_code == 200, r.text
    t = r.json()
    if t["status"] == "HELD":
        # The real engine may hold a test payment (repeat payments from a test session); these
        # tests are about infrastructure, so release it the way an analyst would.
        release_held(t["id"], "A. V.")
    return {**t, "account_id": account["id"]}


def release_held(transfer_id: str, customer_masked: str) -> None:
    analyst, ah = _live._session("ana.analyst")
    try:

        def case_id() -> str | None:
            queue = analyst.get(f"{BFF}/api/ops/alerts", headers=ah).json()["items"]
            for item in queue:
                if item["customer_masked"] != customer_masked:
                    continue
                view = analyst.get(f"{BFF}/api/ops/cases/{item['case_id']}", headers=ah).json()
                if any(x["id"] == transfer_id for x in view.get("transfers", [])):
                    r = analyst.post(f"{BFF}/api/ops/alerts/{item['id']}/assign", headers=ah)
                    return str(r.json()["case_id"])
            return None

        cid = wait_for("the held payment's case", case_id, 60)
        r = analyst.post(
            f"{BFF}/api/ops/cases/{cid}/actions",
            headers={**ah, "Idempotency-Key": str(uuid.uuid4())},
            json={"action": "RELEASE_PAYMENT", "params": {"transfer_id": transfer_id}},
        )
        assert r.status_code == 200, r.text
    finally:
        analyst.close()


@pytest.mark.ac("UC09-AC3")
def test_risk_engine_outage_failsafe_then_deferred_scoring(customer: Any) -> None:
    client, h = customer
    docker("stop", "pbip-risk-engine-1")
    try:
        t = pay(client, h, external=False)
        source = sql(f"select risk_decision_source from payments.transfers where id = '{t['id']}'")
        assert source == "FAILSAFE"
        assert t["status"] in ("COMPLETED", "AUTHORISED", "FUNDS_RESERVED"), t
    finally:
        docker("start", "pbip-risk-engine-1")
    # No decision is lost: once the engine is back, the fail-safe payment gets its assessment.
    count = f"select count(*) from risk.assessments where subject_id = '{t['id']}'"
    wait_for("deferred risk assessment", lambda: sql(count) == "1", 120)


def test_redis_restart_outbox_drains_and_consumers_resume(customer: Any) -> None:
    client, h = customer
    # Settle slowly so the bank's callback lands while Redis is down.
    network({"reject_rate": 0, "timeout_rate": 0, "settle_delay_min_s": 8, "settle_delay_max_s": 9})
    try:
        t = pay(client, h, external=True)
        status = f"select status from payments.transfers where id = '{t['id']}'"
        wait_for("submission to the network", lambda: sql(status) == "SENT_TO_NETWORK", 30)
        docker("stop", "pbip-redis-1")
        try:
            # The callback completes the transfer in Postgres; its event waits in the outbox.
            wait_for("completion during the outage", lambda: sql(status) == "COMPLETED", 60)
            stuck = (
                # Rows hold the whole event envelope; the transfer id is in its payload.
                "select count(*) from payments.outbox where published_at is null "
                f"and payload->'payload'->>'transfer_id' = '{t['id']}'"
            )
            assert int(sql(stuck)) >= 1, "the completion event should be waiting in the outbox"
        finally:
            docker("start", "pbip-redis-1")
        pending = "select count(*) from payments.outbox where published_at is null"
        wait_for("outbox to drain", lambda: sql(pending) == "0", 120)
        fact = f"select final_status from intel.transfer_facts where transfer_id = '{t['id']}'"
        wait_for("intelligence consumer to record it", lambda: sql(fact) == "COMPLETED", 120)
    finally:
        wait_for(
            "redis back",
            lambda: (
                subprocess.run(
                    ["docker", "exec", "pbip-redis-1", "redis-cli", "ping"],
                    capture_output=True,
                    text=True,
                ).stdout.strip()
                == "PONG"
            ),
            60,
        )
        network(NETWORK_DEFAULTS)


def test_network_timeout_reverses_and_returns_funds(customer: Any) -> None:
    client, h = customer
    network({"reject_rate": 0, "timeout_rate": 1, "settle_delay_min_s": 1, "settle_delay_max_s": 2})
    try:
        before = {
            a["id"]: a["available_balance"]["amount_minor"]
            for a in client.get(f"{BFF}/api/accounts", headers=h).json()["items"]
        }
        t = pay(client, h, external=True, amount_minor=250_00)
        view = (
            "select status || ':' || coalesce(failure_code, '') "
            f"from payments.transfers where id = '{t['id']}'"
        )
        # 30 s network timeout plus the expiry job's cadence.
        final = wait_for("reversal", lambda: sql(view).startswith("REVERSED") and sql(view), 120)
        assert final == "REVERSED:NETWORK_TIMEOUT", final
        after = {
            a["id"]: a["available_balance"]["amount_minor"]
            for a in client.get(f"{BFF}/api/accounts", headers=h).json()["items"]
        }
        # The principal comes back; at most the transfer fee is kept.
        fee = int(t.get("fee", {}).get("amount_minor", 0))
        assert before[t["account_id"]] - after[t["account_id"]] in (0, fee)
    finally:
        network(NETWORK_DEFAULTS)
