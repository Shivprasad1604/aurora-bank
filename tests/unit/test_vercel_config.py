"""vercel.json: API proxy order, security headers and the committed placeholder (ADR 0021)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API = "https://aurora-bff.onrender.com"
AUTH = "https://aurora-keycloak.onrender.com"


def _tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("vercel_config", ROOT / "tools/vercel_config.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_api_and_auth_are_proxied_before_the_spa_fallback() -> None:
    cfg = _tool().render(API, AUTH)
    rewrites = cfg["rewrites"]
    assert [r["source"] for r in rewrites] == ["/api/:path*", "/auth/:path*", "/(.*)"]
    assert rewrites[0]["destination"] == f"{API}/api/:path*"
    assert rewrites[1]["destination"] == f"{API}/auth/:path*"
    assert rewrites[2]["destination"] == "/index.html"


def test_security_headers_match_what_nginx_served() -> None:
    cfg = _tool().render(API, AUTH)
    headers = {h["key"]: h["value"] for h in cfg["headers"][0]["headers"]}
    csp = headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "'unsafe-inline'" not in csp.split("script-src")[1].split(";")[0]
    assert f"form-action 'self' {AUTH}" in csp
    assert headers["X-Frame-Options"] == "DENY" and headers["Referrer-Policy"] == "no-referrer"
    assert "max-age=31536000" in headers["Strict-Transport-Security"]


def test_build_forces_the_production_ui() -> None:
    cfg = _tool().render(API, AUTH)
    assert cfg["buildCommand"].startswith("VITE_ENV=prod ")  # no dev OTP inbox in the UI


def test_committed_file_is_the_placeholder_not_someones_host() -> None:
    committed = json.loads((ROOT / "vercel.json").read_text("utf-8"))
    assert committed == _tool().render(_tool().PLACEHOLDER_API, _tool().PLACEHOLDER_AUTH), (
        "commit the placeholder file; generate real URLs with tools/vercel_config.py "
        "only in your deployment branch"
    )


def test_urls_must_be_plain_https_origins() -> None:
    import pytest

    for bad in (
        "http://x.onrender.com",
        "https://x.onrender.com/",
        "https://x.onrender.com/api",
        "x",
    ):
        with pytest.raises(SystemExit):
            _tool().render(bad, AUTH)


def test_domain_option_derives_api_and_auth_hosts(tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    import sys

    tool = _tool()
    monkeypatch.setattr(tool, "OUT", tmp_path / "vercel.json")
    monkeypatch.setattr(sys, "argv", ["vercel_config", "--domain", "203-0-113-7.sslip.io"])
    tool.main()
    cfg = json.loads((tmp_path / "vercel.json").read_text("utf-8"))
    assert cfg["rewrites"][0]["destination"] == "https://api.203-0-113-7.sslip.io/api/:path*"
