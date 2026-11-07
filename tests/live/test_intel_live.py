"""Live intelligence checks (`make test-live`, stack up and seeded): customer journeys through
the BFF, UC11-AC5 collect throughput/latency and UC12-AC6 recommendation latency, measured
inside the compose network."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

_spec = importlib.util.spec_from_file_location(
    "live_login", Path(__file__).with_name("test_login_mfa.py")
)
assert _spec and _spec.loader
_login = importlib.util.module_from_spec(_spec)
sys.modules["live_login"] = _login
_spec.loader.exec_module(_login)
BFF, _user, browser, login = _login.BFF, _login._user, _login.browser, _login.login

pytestmark = pytest.mark.live
ROOT = Path(__file__).resolve().parents[2]
CREDS = ROOT / "infra" / "keycloak" / "dev-credentials.json"
DEMO = {"asha.verma", "rahul.mehta", "meera.iyer", "vikram.singh", "priya.nair", "arjun.rao"}
IN_NETWORK_BFF = "http://bff:8080"


def _session(username: str) -> tuple[Any, dict[str, str]]:
    u = _user(username)
    client = browser()
    sid = login(client, u["username"], u["password"], u["totp_base32"])
    h = {"Cookie": f"__Host-aurora_sid={sid}"}
    h["X-CSRF-Token"] = client.get(f"{BFF}/auth/me", headers=h).json()["csrf_token"]
    return client, h


def _load(requests: list[dict[str, Any]], rps: int, seconds: int, ok: int) -> dict[str, Any]:
    script = (ROOT / "tests" / "load" / "http_load.py").read_text(encoding="utf-8")
    env = {**os.environ, "REQUESTS": json.dumps(requests)}
    out = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "pbip_default",
            "-e",
            "REQUESTS",
            "-e",
            f"RPS={rps}",
            "-e",
            f"SECONDS={seconds}",
            "-e",
            f"OK={ok}",
            "pbip/intelligence:dev",
            "python",
            "-",
        ],
        input=script,
        capture_output=True,
        text=True,
        env=env,
        timeout=180,
        check=False,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    result: dict[str, Any] = json.loads(out.stdout.strip().splitlines()[-1])
    return result


def test_customer_insights_products_and_recommendations_via_bff() -> None:
    client, h = _session("priya.nair")
    try:
        for path in (
            "/api/insights/summary",
            "/api/insights/spending",
            "/api/products",
            "/api/recommendations",
            "/api/consents",
            "/api/risk-profile/questionnaire",
        ):
            r = client.get(f"{BFF}{path}", headers=h)
            assert r.status_code == 200, (path, r.text)
        recos = client.get(f"{BFF}/api/recommendations", headers=h).json()
        assert recos["items"]
        emi = client.post(
            f"{BFF}/api/loans/emi",
            headers=h,
            json={
                "principal": {"amount_minor": 1_00_000_00, "currency": "INR"},
                "annual_rate_bps": 1200,
                "tenure_months": 12,
            },
        )
        assert emi.json()["emi"]["amount_minor"] == 8_884_88
        assert client.get(f"{BFF}/api/ops/analytics/overview", headers=h).status_code == 403
    finally:
        client.close()


@pytest.mark.ac("UC11-AC5")
@pytest.mark.ac("UC12-AC6")
def test_collect_200_events_per_second_and_recommendation_latency() -> None:
    """10 sessions send 20-event batches (the SDK's batch size) at 10 req/s = 200 events/s
    through BFF → intelligence; recommendations are read at 20 req/s."""
    users = json.loads(CREDS.read_text(encoding="utf-8"))
    load_users = [
        u["username"] for u in users if u["roles"] == ["CUSTOMER"] and u["username"] not in DEMO
    ][:10]
    sessions = [_session(name) for name in load_users]
    collect, recos = [], []
    try:
        for client, h in sessions:
            r = client.put(
                f"{BFF}/api/consents",
                headers=h,
                json={
                    "purposes": [
                        {"purpose": "ANALYTICS", "granted": True},
                        {"purpose": "PERSONALISATION", "granted": True},
                    ],
                    "notice_version": "2026-10",
                },
            )
            assert r.status_code == 200, r.text
            batch = {
                "events": [
                    {
                        "event_name": "page_view",
                        "session_id": f"load-{i % 7}",
                        "page": "/app/insights",
                        "device_type": "desktop",
                    }
                    for i in range(20)
                ]
            }
            collect.append(
                {
                    "method": "POST",
                    "url": f"{IN_NETWORK_BFF}/api/collect",
                    "headers": h,
                    "body": batch,
                }
            )
            recos.append(
                {"method": "GET", "url": f"{IN_NETWORK_BFF}/api/recommendations", "headers": h}
            )
    finally:
        for client, _ in sessions:
            client.close()
    res = _load(collect, rps=10, seconds=20, ok=202)
    sys.stdout.write(f"collect {res}\n")
    assert res["errors"] == 0, res
    assert res["achieved_rps"] * 20 >= 190
    assert res["p95_ms"] < 100, res
    res = _load(recos, rps=20, seconds=15, ok=200)
    sys.stdout.write(f"recommendations {res}\n")
    assert res["errors"] == 0, res
    assert res["p95_ms"] < 300, res


@pytest.mark.ac("UC08-AC5")
def test_assistant_streams_through_the_bff() -> None:
    client, h = _session("vikram.singh")
    try:
        conv = client.post(f"{BFF}/api/assistant/conversations", headers=h)
        assert conv.status_code == 201, conv.text
        cid = conv.json()["id"]
        with client.stream(
            "POST",
            f"{BFF}/api/assistant/conversations/{cid}/messages",
            headers=h,
            json={"content": "What is my balance?"},
        ) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            body = "".join(r.iter_text())
        events = [line[6:].strip() for line in body.splitlines() if line.startswith("event:")]
        assert events[0] == "tool_status" and events[-1] == "done"
        assert "text_delta" in events
        refusal = client.post(
            f"{BFF}/api/assistant/conversations/{cid}/messages",
            headers=h,
            json={"content": "Transfer ₹5,000 to Rahul"},
        )
        assert "/app/transfer" in refusal.text
        # No CSRF token → the BFF rejects the mutation before it reaches the service.
        bad = client.post(f"{BFF}/api/assistant/conversations", headers={"Cookie": h["Cookie"]})
        assert bad.status_code == 403
    finally:
        client.close()
