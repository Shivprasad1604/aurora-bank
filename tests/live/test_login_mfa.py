"""Live end-to-end login with password + TOTP against the running stack (`make test-live`).

Browser-less: follows the real redirects through the BFF and Keycloak's login pages, then
calls a protected API through the BFF → payments_core with the real access token.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import httpx
import pytest
from bs4 import BeautifulSoup
from payments_core.seed.totp import totp

pytestmark = pytest.mark.live

BFF = "http://localhost:8080"
CREDS = Path(__file__).resolve().parents[2] / "infra" / "keycloak" / "dev-credentials.json"


class Browser(httpx.Client):
    """Minimal browser cookie behaviour for http://localhost.

    Browsers treat localhost as a secure context (Secure cookies are sent over http) and
    ignore ports when matching cookies. httpx's cookie jar does neither, so this client keeps
    a simple name → value store and sends it on every request.
    """

    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        super().__init__(
            timeout=20, event_hooks={"request": [self._attach], "response": [self._collect]}
        )

    def _attach(self, request: httpx.Request) -> None:
        self.cookies.clear()
        if self.store:
            request.headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.store.items())

    def _collect(self, response: httpx.Response) -> None:
        for header in response.headers.get_list("set-cookie"):
            name, _, rest = header.partition("=")
            value = rest.split(";", 1)[0]
            if "max-age=0" in header.lower() or not value:
                self.store.pop(name.strip(), None)
            else:
                self.store[name.strip()] = value


def browser() -> Browser:
    return Browser()


def _user(name: str) -> dict[str, str]:
    users = json.loads(CREDS.read_text(encoding="utf-8"))
    return next(u for u in users if u["username"] == name)


def _form(html: str, form_id: str) -> tuple[str, dict[str, str]]:
    soup = BeautifulSoup(html, "html.parser")
    form = soup.find("form", id=form_id)
    assert form is not None, f"form {form_id} not found"
    inputs = {i.get("name"): i.get("value", "") for i in form.find_all("input") if i.get("name")}
    return str(form["action"]), inputs


def login(client: httpx.Client, username: str, password: str, otp_secret: str) -> str:
    """Returns the BFF session id after a full password + TOTP login."""
    r = client.get(f"{BFF}/auth/login", follow_redirects=False)
    assert r.status_code == 302
    page = client.get(r.headers["location"])
    action, fields = _form(page.text, "kc-form-login")
    fields.update(username=username, password=password)
    otp_page = client.post(action, data=fields)
    assert otp_page.status_code == 200, otp_page.text[:500]
    action, fields = _form(otp_page.text, "kc-otp-login-form")
    fields["otp"] = totp(otp_secret)
    done = client.post(action, data=fields, follow_redirects=False)
    if done.status_code == 200:
        # Keycloak refuses a code already used in this 30 s window (replay protection), so a
        # quick re-run needs the next code — exactly what a person would type.
        time.sleep(30 - time.time() % 30 + 1)
        action, fields = _form(done.text, "kc-otp-login-form")
        fields["otp"] = totp(otp_secret)
        done = client.post(action, data=fields, follow_redirects=False)
    assert done.status_code == 302 and "/auth/callback" in done.headers["location"]
    cb = client.get(done.headers["location"], follow_redirects=False)
    assert cb.status_code == 302, cb.text
    m = re.search(r"__Host-aurora_sid=([^;]+)", ";".join(cb.headers.get_list("set-cookie")))
    assert m, "no session cookie"
    return m.group(1)


def test_customer_login_with_mfa_and_read_accounts() -> None:
    u = _user("asha.verma")
    with browser() as client:
        sid = login(client, u["username"], u["password"], u["totp_base32"])
        h = {"Cookie": f"__Host-aurora_sid={sid}"}
        me = client.get(f"{BFF}/auth/me", headers=h)
        assert me.status_code == 200
        assert me.json()["username"] == "asha.verma"
        accounts = client.get(f"{BFF}/api/accounts", headers=h)
        assert accounts.status_code == 200, accounts.text
        assert accounts.json()["items"], "Asha has at least one account"
        # A customer cannot reach staff endpoints.
        assert client.get(f"{BFF}/api/ops/audit", headers=h).status_code == 403


def test_wrong_otp_is_rejected() -> None:
    u = _user("rahul.mehta")
    with browser() as client:
        r = client.get(f"{BFF}/auth/login", follow_redirects=False)
        page = client.get(r.headers["location"])
        action, fields = _form(page.text, "kc-form-login")
        fields.update(username=u["username"], password=u["password"])
        otp_page = client.post(action, data=fields)
        action, fields = _form(otp_page.text, "kc-otp-login-form")
        fields["otp"] = "000000" if totp(u["totp_base32"]) != "000000" else "111111"
        bad = client.post(action, data=fields, follow_redirects=False)
        assert bad.status_code == 200  # stays on the OTP page with an error
        assert "/auth/callback" not in bad.headers.get("location", "")


def test_compliance_officer_can_verify_audit_chain() -> None:
    u = _user("carl.compliance")
    with browser() as client:
        sid = login(client, u["username"], u["password"], u["totp_base32"])
        h = {"Cookie": f"__Host-aurora_sid={sid}"}
        csrf = client.get(f"{BFF}/auth/me", headers=h).json()["csrf_token"]
        r = client.post(f"{BFF}/api/ops/audit/verify", headers={**h, "X-CSRF-Token": csrf})
        assert r.status_code == 200 and r.json()["valid"] is True
