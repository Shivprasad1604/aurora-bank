"""Live: external transfer through BFF → payments_core → HTTP mock network → worker → signed
callback → COMPLETED, with live status over SSE-backed polling (`make test-live`)."""

from __future__ import annotations

import importlib.util
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

# Shared live-login helpers (tests are not a package; load the module by path).
_spec = importlib.util.spec_from_file_location(
    "live_login", Path(__file__).with_name("test_login_mfa.py")
)
assert _spec and _spec.loader
_login = importlib.util.module_from_spec(_spec)
sys.modules["live_login"] = _login
_spec.loader.exec_module(_login)
BFF, _user, browser, login = _login.BFF, _login._user, _login.browser, _login.login

pytestmark = pytest.mark.live
KC_TOKEN = "http://localhost:8081/realms/aurora/protocol/openid-connect/token"


def _service_token() -> str:
    r = httpx.post(
        KC_TOKEN,
        data={
            "grant_type": "client_credentials",
            "client_id": "pbip-workers",
            "client_secret": "change-me-workers-secret",
        },
    )
    r.raise_for_status()
    return str(r.json()["access_token"])


def _session(username: str) -> tuple[Any, dict[str, str]]:
    u = _user(username)
    client = browser()
    sid = login(client, u["username"], u["password"], u["totp_base32"])
    h = {"Cookie": f"__Host-aurora_sid={sid}"}
    h["X-CSRF-Token"] = client.get(f"{BFF}/auth/me", headers=h).json()["csrf_token"]
    return client, h


def test_external_transfer_completes_end_to_end() -> None:
    # Deterministic network for the test: no random rejects/timeouts, short settlement.
    httpx.post(
        "http://localhost:8001/mock-network/v1/admin/behaviour",
        headers={"Authorization": f"Bearer {_service_token()}"},
        json={
            "reject_rate": 0,
            "timeout_rate": 0,
            "settle_delay_min_s": 1,
            "settle_delay_max_s": 3,
        },
    ).raise_for_status()
    # Each live test uses its own user: Keycloak rejects re-use of a TOTP code in its window.
    for username in ("meera.iyer", "rahul.mehta", "arjun.rao"):
        client, h = _session(username)
        payees = client.get(f"{BFF}/api/payees", headers=h).json()["items"]
        external = next(
            (p for p in payees if not p["is_internal"] and p["status"] == "ACTIVE"), None
        )
        if external:
            break
        client.close()
    assert external, "no demo user with an active external payee"
    try:
        account = client.get(f"{BFF}/api/accounts", headers=h).json()["items"][0]
        r = client.post(
            f"{BFF}/api/transfers",
            headers={**h, "Idempotency-Key": str(uuid.uuid4())},
            json={
                "source_account_id": account["id"],
                "payee_id": external["id"],
                "amount": {"amount_minor": 1_234_00, "currency": "INR"},
                "reference": "live test",
            },
        )
        assert r.status_code == 201, r.text
        t = r.json()
        assert t["next_action"] == "OTP" and t["fee"]["amount_minor"] == 250
        code = next(
            i["code"]
            for i in client.get(f"{BFF}/api/dev/otp-inbox", headers=h).json()["items"]
            if i["purpose"] == "TRANSFER_CONFIRM"
        )
        r = client.post(
            f"{BFF}/api/transfers/{t['id']}/confirm",
            headers={**h, "Idempotency-Key": str(uuid.uuid4())},
            json={"otp": code},
        )
        assert r.json()["status"] == "FUNDS_RESERVED", r.text
        deadline = time.time() + 45
        status = ""
        while time.time() < deadline:
            status = client.get(f"{BFF}/api/transfers/{t['id']}", headers=h).json()["status"]
            if status in ("COMPLETED", "REVERSED"):
                break
            time.sleep(1)
        assert status == "COMPLETED"
        timeline = [
            e["to_status"]
            for e in client.get(f"{BFF}/api/transfers/{t['id']}", headers=h).json()["events"]
        ]
        assert timeline[-4:] == ["FUNDS_RESERVED", "SENT_TO_NETWORK", "POSTED", "COMPLETED"]
    finally:
        client.close()
