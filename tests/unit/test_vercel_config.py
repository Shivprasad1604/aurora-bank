"""vercel.json: API proxy order, security headers and the committed placeholder (ADR 0019)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("vercel_config", ROOT / "tools/vercel_config.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_api_and_auth_are_proxied_before_the_spa_fallback() -> None:
    cfg = _tool().render("203-0-113-7.sslip.io")
    rewrites = cfg["rewrites"]
    assert [r["source"] for r in rewrites] == ["/api/:path*", "/auth/:path*", "/(.*)"]
    assert rewrites[0]["destination"] == "https://api.203-0-113-7.sslip.io/api/:path*"
    assert rewrites[1]["destination"] == "https://api.203-0-113-7.sslip.io/auth/:path*"
    assert rewrites[2]["destination"] == "/index.html"


def test_security_headers_match_what_nginx_served() -> None:
    cfg = _tool().render("203-0-113-7.sslip.io")
    headers = {h["key"]: h["value"] for h in cfg["headers"][0]["headers"]}
    csp = headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert "form-action 'self' https://auth.203-0-113-7.sslip.io" in csp
    assert headers["X-Frame-Options"] == "DENY" and headers["Referrer-Policy"] == "no-referrer"
    assert "max-age=31536000" in headers["Strict-Transport-Security"]


def test_build_forces_the_production_ui() -> None:
    cfg = _tool().render("x.test")
    assert cfg["buildCommand"].startswith("VITE_ENV=prod ")  # no dev OTP inbox in the UI


def test_committed_file_is_the_placeholder_not_someones_host() -> None:
    committed = json.loads((ROOT / "vercel.json").read_text("utf-8"))
    assert committed == _tool().render("example.invalid"), (
        "commit the placeholder file; generate real hosts with tools/vercel_config.py "
        "only in your deployment branch"
    )
