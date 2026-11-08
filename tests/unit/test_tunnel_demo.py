"""PC + Cloudflare quick tunnel + Vercel demo layout: env generation and vercel.json (ADR 0022)."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


APP = "https://aurora-bank.vercel.app"


def test_env_keeps_keycloak_under_the_app_origin() -> None:
    env = _load("tunnel_demo").render_env(APP)
    kv = dict(line.split("=", 1) for line in env.splitlines() if "=" in line and line[0] != "#")
    assert kv["ENV"] == "prod" and kv["VITE_ENV"] == "prod"
    assert kv["OIDC_PUBLIC_ISSUER"] == f"{APP}/kc/realms/aurora"
    assert kv["KC_PATH"] == "/kc" and kv["PBIP_APP_URL"] == APP
    assert kv["COMPOSE_PROJECT_NAME"] == "pbipdemo"  # never shares volumes with the dev stack


def test_env_secrets_are_fresh_and_not_the_dev_defaults() -> None:
    tool = _load("tunnel_demo")
    a, b = tool.render_env(APP), tool.render_env(APP)
    assert a != b
    assert "change-me" not in a and "dev-only" not in a
    secret_keys = ("PASSWORD", "SECRET", "KEY", "PEPPER")
    for line in a.splitlines():
        k, _, v = line.partition("=")
        if any(s in k for s in secret_keys) and k not in {
            "LLM_API_KEY",
            "KEYCLOAK_ADMIN",
            "POSTGRES_PASSWORD_FILE",
        }:
            assert len(v) >= 32, k
            assert re.fullmatch(r"[A-Za-z0-9+/=]+", v), f"{k} needs quoting in an env file"


@pytest.mark.parametrize("bad", ["http://x.vercel.app", "https://x.vercel.app/", "x"])
def test_app_url_must_be_a_plain_https_origin(bad: str) -> None:
    with pytest.raises(SystemExit):
        _load("tunnel_demo").render_env(bad)


def test_quick_tunnel_address_is_recognised_in_cloudflared_output() -> None:
    tool = _load("tunnel_demo")
    line = "2026-11-08T09:00:00Z INF |  https://random-words-here.trycloudflare.com  |"
    assert tool.QUICK_URL.search(line).group(0) == "https://random-words-here.trycloudflare.com"


def test_same_origin_keycloak_in_vercel_json() -> None:
    cfg = _load("vercel_config").render("https://x.trycloudflare.com", None)
    sources = [r["source"] for r in cfg["rewrites"]]
    assert sources == ["/api/:path*", "/auth/:path*", "/kc/:path*", "/(.*)"]
    assert cfg["rewrites"][2]["destination"] == "https://x.trycloudflare.com/kc/:path*"
    sec = cfg["headers"][0]
    assert "kc/" in sec["source"], "Keycloak pages must keep Keycloak's own CSP"
    csp = {h["key"]: h["value"] for h in sec["headers"]}["Content-Security-Policy"]
    assert "form-action 'self'" in csp and "https://" not in csp.split("form-action")[1]


def test_proxy_never_exposes_the_keycloak_admin_console() -> None:
    caddy = (ROOT / "infra/tunnel/Caddyfile").read_text("utf-8")
    assert "/kc/admin*" in caddy and "/kc/realms/master*" in caddy and "respond 404" in caddy
    assert "flush_interval -1" in caddy  # streams are not buffered locally


def test_tunnel_overlay_publishes_only_loopback_ports() -> None:
    overlay = (ROOT / "infra/compose/docker-compose.tunnel.yml").read_text("utf-8")
    for m in re.finditer(r'ports: !override \["([^"]+)"', overlay):
        assert m.group(1).startswith("127.0.0.1:"), m.group(1)


def test_vercel_sees_one_static_app_not_services() -> None:
    """A root render.yaml made `vercel link` detect services and reject the build settings."""
    root = Path(__file__).resolve().parents[2]
    assert not (root / "render.yaml").exists()
    cfg = json.loads((root / "vercel.json").read_text("utf-8"))
    assert "services" not in cfg and "experimentalServices" not in cfg
    assert cfg["outputDirectory"] == "apps/web/dist"
