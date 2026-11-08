"""Demo helpers (SPEC §26): `make demo-reset | demo-ato | demo-scam` against the running stack.

Every step goes through the BFF as a real user or staff member would, so balances change only
through the services (ledger rules) and every staff action is audited. Synthetic data only.

  reset  supervisor rejects held payments in open cases, unfreezes customers, closes cases up to
         ₹1,00,000 as GENUINE; mock-network behaviour back to defaults. Demo stacks only.
  ato    account takeover for vikram.singh: sign-in from a new device, a new payee, then a large
         payment to it. The engine should BLOCK or HOLD it; then show "No, this wasn't me".
  scam   authorised push-payment scam for priya.nair: ₹1,80,000 to an existing payee, safety
         questions answered "someone contacted me unexpectedly" → HOLD for an analyst.

OTPs come from the dev inbox (ENV=dev) or, on the VM, from the demo mailbox (Mailpit API).
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import polars as pl

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("live_login", ROOT / "tests/live/test_login_mfa.py")
assert _spec and _spec.loader
_login = importlib.util.module_from_spec(_spec)
sys.modules["live_login"] = _login
_spec.loader.exec_module(_login)
BFF: str = _login.BFF
MAILPIT = os.environ.get("PBIP_MAILPIT_URL", "http://localhost:8025")
NETWORK_DEFAULTS = {
    "reject_rate": 0.02,
    "timeout_rate": 0.01,
    "settle_delay_min_s": 2,
    "settle_delay_max_s": 15,
}


def say(msg: str) -> None:
    sys.stdout.write(msg + "\n")
    sys.stdout.flush()


class User:
    """A signed-in BFF session (password + TOTP, a fresh device every time)."""

    def __init__(self, username: str) -> None:
        u = _login._user(username)
        self.username = username
        self.client = _login.browser()
        sid = _login.login(self.client, u["username"], u["password"], u["totp_base32"])
        self.h = {"Cookie": f"__Host-aurora_sid={sid}"}
        self.h["X-CSRF-Token"] = self.get("/auth/me")["csrf_token"]

    def get(self, path: str) -> Any:
        r = self.client.get(f"{BFF}{path}", headers=self.h)
        r.raise_for_status()
        return r.json()

    def post(self, path: str, body: Any = None, *, idempotent: bool = False) -> httpx.Response:
        headers = {**self.h, **({"Idempotency-Key": str(uuid.uuid4())} if idempotent else {})}
        r: httpx.Response = self.client.post(f"{BFF}{path}", headers=headers, json=body)
        return r

    def otp(self, purpose: str, since: float) -> str:
        """Newest code for `purpose`: dev inbox when available, else the demo mailbox."""
        for _ in range(30):
            r = self.client.get(f"{BFF}/api/dev/otp-inbox", headers=self.h)
            if r.status_code == 200:
                codes = sorted(
                    (i for i in r.json()["items"] if i["purpose"] == purpose),
                    key=lambda i: str(i["at"]),
                    reverse=True,
                )
                if codes:
                    return str(codes[0]["code"])
            else:
                msgs = httpx.get(f"{MAILPIT}/api/v1/messages", params={"limit": 20}).json()
                for m in msgs.get("messages", []):
                    body = httpx.get(f"{MAILPIT}/api/v1/message/{m['ID']}").json().get("Text", "")
                    found = re.search(r"\b(\d{6})\b", body)
                    if found:
                        return found.group(1)
            time.sleep(1)
        raise SystemExit(f"no {purpose} OTP arrived for {self.username} (since {since})")


def pay(
    user: User, payee_id: str, amount_minor: int, *, scam_answers: bool = False
) -> dict[str, Any]:
    accounts = user.get("/api/accounts")["items"]
    account = max(accounts, key=lambda a: a["available_balance"]["amount_minor"])
    if account["available_balance"]["amount_minor"] < amount_minor:
        raise SystemExit(f"{user.username}: not enough money in any account for this demo payment")
    r = user.post(
        "/api/transfers",
        {
            "source_account_id": account["id"],
            "payee_id": payee_id,
            "amount": {"amount_minor": amount_minor, "currency": "INR"},
            "reference": "demo",
        },
        idempotent=True,
    )
    if r.status_code != 201:
        say(f"   transfer refused: {r.status_code} {r.json().get('title', r.text)}")
        return dict(r.json())
    t = r.json()
    say(f"   risk band {t.get('risk_band')}; next step {t.get('next_action')}")
    if t.get("next_action") == "QUESTIONNAIRE":
        t = user.post(
            f"/api/transfers/{t['id']}/questionnaire",
            {
                "asked_to_move_money": False,
                "contacted_unexpectedly": scam_answers,
                "promised_returns": False,
            },
        ).json()
        say(f"   safety questions answered; now {t.get('status')} / {t.get('next_action')}")
    if t.get("next_action") == "OTP":
        sent = time.time()
        code = user.otp("TRANSFER_CONFIRM", sent)
        t = user.post(f"/api/transfers/{t['id']}/confirm", {"otp": code}, idempotent=True).json()
    say(f"   transfer {t.get('id', '')[:8]} → {t.get('status')}")
    return dict(t)


def network(behaviour: dict[str, float]) -> None:
    token = _login_service_token()
    httpx.post(
        "http://localhost:8001/mock-network/v1/admin/behaviour",
        headers={"Authorization": f"Bearer {token}"},
        json=behaviour,
    ).raise_for_status()


def _login_service_token() -> str:
    secret = os.environ.get("PBIP_WORKERS_CLIENT_SECRET", "change-me-workers-secret")
    r = httpx.post(
        "http://localhost:8081/realms/aurora/protocol/openid-connect/token",
        data={
            "grant_type": "client_credentials",
            "client_id": "pbip-workers",
            "client_secret": secret,
        },
    )
    r.raise_for_status()
    return str(r.json()["access_token"])


def reset() -> None:
    sam = User("sam.supervisor")
    queue = sam.get("/api/ops/alerts")["items"]
    rejected = unfrozen = closed = 0
    for case_id in sorted({str(a["case_id"]) for a in queue}):
        view = sam.get(f"/api/ops/cases/{case_id}")
        for t in view.get("transfers", []):
            if t["status"] == "HELD":
                r = sam.post(
                    f"/api/ops/cases/{case_id}/actions",
                    {"action": "REJECT_PAYMENT", "params": {"transfer_id": t["id"]}},
                    idempotent=True,
                )
                rejected += r.status_code == 200
        r = sam.post(
            f"/api/ops/cases/{case_id}/actions",
            {"action": "UNFREEZE", "params": {}},
            idempotent=True,
        )
        unfrozen += r.status_code == 200
        r = sam.post(
            f"/api/ops/cases/{case_id}/close",
            {"outcome": "GENUINE", "notes": "Demo reset"},
            idempotent=True,
        )
        closed += r.status_code == 200
    network(NETWORK_DEFAULTS)
    say(
        f"demo reset: {len({a['case_id'] for a in queue})} open cases; rejected {rejected} held "
        f"payments, sent {unfrozen} unfreezes, closed {closed} cases (higher-value closures wait "
        "for a second supervisor); network behaviour back to defaults"
    )


def ato() -> None:
    say("Account takeover — vikram.singh")
    say("1. A fraudster signs in from a new device (password + TOTP phished)")
    vikram = User("vikram.singh")
    existing = {p["last4"] for p in vikram.get("/api/payees")["items"]}
    target = (
        pl.read_parquet(ROOT / "data/out/external_accounts.parquet")
        .filter(pl.col("status") == "ACTIVE")
        # Takeover money usually goes to a mule account.
        .filter(pl.col("is_mule"))
        .filter(~pl.col("account_number").str.slice(-4).is_in(list(existing)))
        .sample(n=1, seed=int(time.time()))
        .row(0, named=True)
    )
    say(f"2. adds a new payee {target['holder_name']} ••{target['account_number'][-4:]}")
    sent = time.time()
    r = vikram.post(
        "/api/payees",
        {
            "display_name": target["holder_name"],
            "account_number": target["account_number"],
            "bank_code": target["bank_code"],
        },
        idempotent=True,
    )
    r.raise_for_status()
    pending = r.json()
    code = vikram.otp("PAYEE_ADD", sent)
    vikram.post(f"/api/payees/{pending['payee_id']}/confirm", {"otp": code}, idempotent=True)
    say("3. and tries to send ₹45,000 straight away (just under the new-payee cap)")
    pay(vikram, pending["payee_id"], 45_000_00)
    say(
        "Next: sign in as vikram.singh → Security centre → “No, this wasn't me” (freezes payments)."
    )


def scam() -> None:
    say("Authorised push-payment scam — priya.nair")
    priya = User("priya.nair")
    payees = [
        p
        for p in priya.get("/api/payees")["items"]
        if p["status"] == "ACTIVE" and not p["is_internal"]
    ]
    if not payees:
        raise SystemExit("priya.nair has no active external payee")
    say(f"1. a 'bank officer' tells Priya to move ₹1,80,000 to {payees[0]['display_name']}")
    say("2. she answers the safety questions: someone contacted her unexpectedly")
    result = pay(priya, payees[0]["id"], 1_80_000_00, scam_answers=True)
    if result.get("status") == "HELD":
        say("Next: sign in as ana.analyst → Alerts & cases → the held ₹1,80,000 payment.")
    else:
        say(
            f"The engine decided {result.get('status')} (risk band {result.get('risk_band')}); "
            "Ana still sees the alert under Alerts & cases. Run `make demo-reset` for a clean "
            "customer if you want the HOLD path."
        )


def main() -> None:
    # Amounts print with "₹"; Windows consoles default to a legacy code page.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("scenario", choices=["reset", "ato", "scam"])
    {"reset": reset, "ato": ato, "scam": scam}[ap.parse_args().scenario]()


if __name__ == "__main__":
    main()
