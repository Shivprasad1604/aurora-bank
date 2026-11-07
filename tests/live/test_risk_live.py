"""Live risk-engine checks (`make test-live`, stack up and seeded):
UC09-AC2 latency at 50 req/s; transfers scored by the real engine; fail-safe when it is down."""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

import httpx
import polars as pl
import pytest

pytestmark = pytest.mark.live
DATA = Path(__file__).resolve().parents[2] / "data" / "out"
KC_TOKEN = "http://localhost:8081/realms/aurora/protocol/openid-connect/token"


def service_token() -> str:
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


@pytest.mark.ac("UC09-AC2")
def test_scoring_p99_under_150ms_at_50_rps() -> None:
    """Measured inside the compose network (where payments_core calls the engine)."""
    import json
    import os

    rows = (
        pl.read_parquet(DATA / "transfers.parquet")
        .filter(pl.col("payee_id").is_not_null())
        .sample(n=300, seed=3)
        .iter_rows(named=True)
    )
    bodies = [
        {
            "subject_type": "TRANSFER",
            "subject_id": str(uuid.uuid4()),
            "customer_id": r["customer_id"],
            "amount": {"amount_minor": r["amount_minor"], "currency": "INR"},
            "transfer_type": r["type"],
            "source_account_id": r["source_account_id"],
            "payee_id": r["payee_id"],
            "device_id": r["device_id"],
            "city": r["city"],
        }
        for r in rows
    ]
    script = (Path(__file__).resolve().parents[1] / "load" / "risk_load.py").read_text()
    env = {**os.environ, "TOKEN": service_token(), "BODIES": json.dumps(bodies)}
    out = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "pbip_default",
            "-e",
            "TOKEN",
            "-e",
            "BODIES",
            "-e",
            "RPS=50",
            "-e",
            "SECONDS=20",
            "pbip/risk-engine:dev",
            "python",
            "-",
        ],
        input=script,
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert out.returncode == 0, out.stderr[-3000:]
    result = json.loads(out.stdout)
    sys.stdout.write(f"risk scoring at 50 req/s (in-network): {result}" + chr(10))
    assert result["errors"] == 0 and result["n"] >= 1000
    assert result["p99_ms"] < 150


def _sql(query: str) -> str:
    """One value from the stack's Postgres (admin role from the local .env)."""
    env = (Path(__file__).resolve().parents[2] / "infra/compose/.env").read_text(encoding="utf-8")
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


def _docker(*args: str) -> None:
    subprocess.run(["docker", *args], check=True, capture_output=True)


@pytest.mark.ac("UC09-AC3")
def test_transfer_falls_back_to_failsafe_when_engine_down() -> None:
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "live_transfers", Path(__file__).with_name("test_transfers_live.py")
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["live_transfers"] = mod
    spec.loader.exec_module(mod)
    BFF, _session = mod.BFF, mod._session  # noqa: N806

    client, h = _session("arjun.rao")
    try:
        account = client.get(f"{BFF}/api/accounts", headers=h).json()["items"][0]
        payees = client.get(f"{BFF}/api/payees", headers=h).json()["items"]
        payee = next(p for p in payees if p["status"] == "ACTIVE")

        def create(amount: int) -> dict:
            r = client.post(
                f"{BFF}/api/transfers",
                headers={**h, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "source_account_id": account["id"],
                    "payee_id": payee["id"],
                    "amount": {"amount_minor": amount, "currency": "INR"},
                },
            )
            assert r.status_code == 201, r.text
            return r.json()

        engine_up = create(100_00)
        # Scored by the real engine: an assessment exists for this very transfer.
        source = "select risk_decision_source from payments.transfers where id = '{}'"
        assert _sql(source.format(engine_up["id"])) == "ENGINE"
        assert (
            _sql(f"select count(*) from risk.assessments where subject_id = '{engine_up['id']}'")
            == "1"
        )
        _docker("stop", "pbip-risk-engine-1")
        try:
            down = create(200_00)
            assert (
                _sql(
                    f"select risk_decision_source from payments.transfers where id = '{down['id']}'"
                )
                == "FAILSAFE"
            )
            # Small payments are allowed under the fail-safe policy; larger ones carry the
            # "temporarily limited" message (SPEC 13.5).
            assert down["risk_band"] == "ALLOW" or any(
                "temporarily limited" in m for m in down["risk_messages"]
            ), down
        finally:
            _docker("start", "pbip-risk-engine-1")
    finally:
        client.close()
