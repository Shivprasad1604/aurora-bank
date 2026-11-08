"""Walk through the demo like a browser would and report what works (ADR 0022).

    uv run python tools/demo_verify.py --app https://aurora-bank.vercel.app   # the real thing
    uv run python tools/demo_verify.py --app https://aurora-demo-test.vercel.app --local
                                                  # pretend to be Vercel: send that host to the PC

Checks: sign-in through Keycloak under /kc (password + TOTP), the session cookie, CSRF, a
cross-origin request being refused, a payment with its OTP email (read from Mailpit), the status
reaching a final state by polling, whether the event stream is delivered live or buffered, the
assistant, and that Keycloak's admin console is not public. Uses a synthetic demo customer only.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
FINAL = {"COMPLETED", "CANCELLED", "BLOCKED", "REVERSED", "HELD"}
results: list[tuple[str, bool, str]] = []


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class ToLocalProxy(httpx.HTTPTransport):
    """Send every request to the PC proxy but keep Host, so https://<app> works offline."""

    def __init__(self, target: str) -> None:
        super().__init__()
        self._target = httpx.URL(target)

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request.url = request.url.copy_with(
            scheme=self._target.scheme, host=self._target.host, port=self._target.port
        )
        return super().handle_request(request)


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((name, ok, detail))
    sys.stdout.write(
        f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else "") + "\n"
    )
    sys.stdout.flush()
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--app", required=True, help="https://<project>.vercel.app")
    ap.add_argument(
        "--local", action="store_true", help="map --app's host to http://localhost:8088"
    )
    ap.add_argument("--user", default="asha.verma")
    ap.add_argument("--mailpit", default="http://localhost:8025")
    args = ap.parse_args()
    app = args.app.rstrip("/")
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]  # Windows cp1252 consoles

    demo = _load("demo_helpers", ROOT / "tools/demo.py")
    login = demo._login  # the login helpers demo.py itself uses; patch that instance
    login.BFF = demo.BFF = app
    demo.MAILPIT = args.mailpit
    transport = ToLocalProxy("http://localhost:8088") if args.local else None

    class Browser(login.Browser):  # type: ignore[misc]
        def __init__(self) -> None:
            self.store: dict[str, str] = {}
            httpx.Client.__init__(
                self,
                timeout=30,
                transport=transport,
                headers={"Origin": app},  # browsers always send Origin on POST
                event_hooks={"request": [self._attach], "response": [self._collect]},
            )

    login.browser = Browser

    # 1. sign in: password + TOTP, entirely on the app's own address
    try:
        user = demo.User(args.user)
    except Exception as e:
        check("sign-in with password + TOTP through /kc", False, f"{type(e).__name__}: {e}"[:200])
        return 1
    check("sign-in with password + TOTP through /kc", True, args.user)
    me = user.get("/auth/me")
    check("session cookie accepted and CSRF token issued", bool(me.get("csrf_token")))
    check("API call works (accounts)", bool(user.get("/api/accounts")["items"]))

    # 2. security properties a browser relies on
    foreign = user.client.post(
        f"{app}/api/transfers", headers={**user.h, "Origin": "https://evil.example"}, json={}
    )
    check("state-changing request from another origin is refused", foreign.status_code == 403)
    nocsrf = user.client.post(f"{app}/api/payees", headers={"Cookie": user.h["Cookie"]}, json={})
    check("request without the CSRF header is refused", nocsrf.status_code == 403)
    # No trailing slash: Vercel (trailingSlash=false) would redirect before reaching Caddy.
    admin = user.client.get(f"{app}/kc/admin/master/console", follow_redirects=True)
    master = user.client.get(f"{app}/kc/realms/master")
    check(
        "Keycloak admin console and master realm are not public",
        admin.status_code == 404 and master.status_code == 404,
        f"{admin.status_code}/{master.status_code}",
    )
    check(
        "no CORS headers are sent",
        "access-control-allow-origin"
        not in user.client.get(f"{app}/auth/me", headers=user.h).headers,
    )

    # 3. a payment with its OTP from Mailpit, and the status via polling
    payees = user.get("/api/payees")["items"]
    if not payees:
        check("payment", False, "demo customer has no payee")
    else:
        t = demo.pay(user, payees[0]["id"], 10000)
        ok = t.get("status") in FINAL | {"AUTHORISED", "PROCESSING", "POSTED"} and "id" in t
        check("payment created, OTP email read from Mailpit, confirmed", ok, str(t.get("status")))
        if "id" in t:
            status = t.get("status")
            for _ in range(20):
                if status in FINAL:
                    break
                time.sleep(3)
                status = user.get(f"/api/transfers/{t['id']}")["status"]
            check("status reaches a final state by polling", status in FINAL, str(status))
            # 4. is the event stream live or buffered? informational, not a failure either way
            start = time.time()
            first = None
            try:
                with user.client.stream(
                    "GET", f"{app}/api/transfers/{t['id']}/events", headers=user.h, timeout=12
                ) as r:
                    for line in r.iter_lines():
                        if line:
                            first = time.time() - start
                            break
            except httpx.HTTPError as e:
                sys.stdout.write(f"[info] event stream ended with {type(e).__name__}\n")
            how = "live" if first is not None and first < 3 else "late or none (polling covers it)"
            sys.stdout.write(f"[info] event stream: first data {how}\n")

    # 5. assistant (a streamed POST; buffered streams still deliver the whole answer)
    conv = user.post("/api/assistant/conversations")
    if conv.status_code == 201:
        r = user.post(
            f"/api/assistant/conversations/{conv.json()['id']}/messages",
            {"content": "What is my total balance?"},
        )
        check(
            "assistant answers", r.status_code == 200 and "text_delta" in r.text, str(r.status_code)
        )
    else:
        check("assistant answers", False, f"conversation {conv.status_code}")

    failed = [n for n, ok, _ in results if not ok]
    sys.stdout.write(f"\n{len(results) - len(failed)}/{len(results)} checks passed\n")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
