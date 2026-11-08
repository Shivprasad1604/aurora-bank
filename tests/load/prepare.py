"""Prepare k6 load tests: sign in N seeded customers (password + TOTP, like a browser) and record
what each virtual user needs. k6 cannot drive the Keycloak MFA form, so sessions are made here.

    uv run python tests/load/prepare.py --users 200

Writes (git-ignored, contain live session cookies; delete after the run):
  tests/load/.sessions.json  [{username, cookie, csrf, account_id, payee_id}]
  tests/load/.risk.json      {token, bodies}  with --risk-only: service token + scoring requests
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import polars as pl

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
KC_TOKEN = "http://localhost:8081/realms/aurora/protocol/openid-connect/token"

_spec = importlib.util.spec_from_file_location("live_login", ROOT / "tests/live/test_login_mfa.py")
assert _spec and _spec.loader
_login = importlib.util.module_from_spec(_spec)
sys.modules["live_login"] = _login
_spec.loader.exec_module(_login)


def session_for(user: dict[str, Any]) -> dict[str, Any] | None:
    """Log one customer in and pick their richest account and an active payee."""
    # The BFF allows 20 logins per minute per IP (a security control we keep); every login here
    # comes from one IP, so wait for the bucket to refill and retry.
    for _ in range(60):
        client = _login.browser()
        try:
            sid = _login.login(client, user["username"], user["password"], user["totp_base32"])
            break
        except AssertionError:
            client.close()
            time.sleep(6)
    else:
        return None
    bff = _login.BFF
    h = {"Cookie": f"__Host-aurora_sid={sid}"}
    csrf = client.get(f"{bff}/auth/me", headers=h).json()["csrf_token"]
    accounts = client.get(f"{bff}/api/accounts", headers=h).json()["items"]
    payees = client.get(f"{bff}/api/payees", headers=h).json()["items"]
    active = [p for p in payees if p["status"] == "ACTIVE"]
    # Internal payees settle on our own ledger: load measures us, not the mock network.
    payee = next((p for p in active if p["is_internal"]), active[0] if active else None)
    if not accounts:
        return None
    richest = max(accounts, key=lambda a: a["available_balance"]["amount_minor"])
    return {
        "username": user["username"],
        "cookie": f"__Host-aurora_sid={sid}",
        "csrf": csrf,
        "account_id": richest["id"],
        "payee_id": payee["id"] if payee else None,
    }


def touch(session: dict[str, Any]) -> None:
    """Use the session once, resetting its idle timer."""
    r = httpx.get(f"{_login.BFF}/auth/me", headers={"Cookie": session["cookie"]})
    r.raise_for_status()


def service_token() -> str:
    secret = "change-me-workers-secret"
    env = ROOT / "infra/compose/.env"
    for line in env.read_text("utf-8").splitlines() if env.exists() else []:
        if line.startswith("PBIP_WORKERS_CLIENT_SECRET="):
            secret = line.split("=", 1)[1].strip()
    r = httpx.post(
        KC_TOKEN,
        data={
            "grant_type": "client_credentials",
            "client_id": "pbip-workers",
            "client_secret": secret,
        },
    )
    r.raise_for_status()
    return str(r.json()["access_token"])


def risk_bodies(n: int) -> list[dict[str, Any]]:
    rows = (
        pl.read_parquet(ROOT / "data/out/transfers.parquet")
        .filter(pl.col("payee_id").is_not_null())
        .sample(n=n, seed=3)
        .iter_rows(named=True)
    )
    return [
        {
            "subject_type": "TRANSFER",
            "subject_id": f"00000000-0000-7000-8000-{i:012d}",
            "customer_id": r["customer_id"],
            "amount": {"amount_minor": r["amount_minor"], "currency": "INR"},
            "transfer_type": r["type"],
            "source_account_id": r["source_account_id"],
            "payee_id": r["payee_id"],
            "device_id": r["device_id"],
            "city": r["city"],
        }
        for i, r in enumerate(rows)
    ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=200)
    ap.add_argument("--parallel", type=int, default=4)
    ap.add_argument(
        "--risk-only",
        action="store_true",
        help="only refresh .risk.json (service tokens are short-lived: run just before risk.js)",
    )
    args = ap.parse_args()
    if args.risk_only:
        (HERE / ".risk.json").write_text(
            json.dumps({"token": service_token(), "bodies": risk_bodies(300)}), "utf-8"
        )
        return
    creds = json.loads((ROOT / "infra/keycloak/dev-credentials.json").read_text("utf-8"))
    customers = [u for u in creds if u["roles"] == ["CUSTOMER"]][: args.users]
    with ThreadPoolExecutor(args.parallel) as pool:
        sessions = [s for s in pool.map(session_for, customers) if s]
        # Pacing makes the logins take ~10 min, and sessions expire after 15 min idle: touch
        # every session now so the suites start with all of them fresh.
        list(pool.map(touch, sessions))
    (HERE / ".sessions.json").write_text(json.dumps(sessions), "utf-8")
    paying = sum(1 for s in sessions if s["payee_id"])
    sys.stdout.write(
        f"{len(sessions)}/{len(customers)} sessions ({paying} with an active payee); "
        "wrote tests/load/.sessions.json\n"
    )


if __name__ == "__main__":
    main()
