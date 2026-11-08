import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from bff.app import SECURITY_HEADERS, _safe_return_to
from bff.login_events import truncate_ip
from bff.routes import ROUTES, match
from bff.sessions import COOKIE
from pbip_common.events import EventEnvelope, Streams


async def test_login_redirect_uses_pkce_and_state(harness: Any) -> None:
    r = await harness.client.get("/auth/login")
    assert r.status_code == 302
    q = parse_qs(urlsplit(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"]
    assert len(q["code_challenge"][0]) >= 43
    assert q["client_id"] == ["aurora-bff"]
    assert q["redirect_uri"] == ["http://bff/auth/callback"]
    assert len(q["state"][0]) >= 32 and len(q["nonce"][0]) >= 32


async def test_callback_rejects_unknown_state(harness: Any) -> None:
    r = await harness.client.get("/auth/callback", params={"code": "x", "state": "forged"})
    assert r.status_code == 401


async def test_full_login_sets_session_and_publishes_login_events(harness: Any) -> None:
    sid = await harness.login()
    me = await harness.client.get("/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["username"] == "asha.verma" and body["roles"] == ["CUSTOMER"]
    assert len(body["csrf_token"]) >= 32
    assert "access_token" not in me.text and "refresh_token" not in me.text
    types = [
        EventEnvelope.from_stream_fields(f).event_type
        for _, f in await harness.redis.xrange(Streams.LOGINS)
    ]
    assert types == ["LoginSucceeded", "DeviceSeen"]
    # a second login from the same device: no new DeviceSeen, and a fresh session id
    sid2 = await harness.login()
    assert sid2 != sid
    types = [
        EventEnvelope.from_stream_fields(f).event_type
        for _, f in await harness.redis.xrange(Streams.LOGINS)
    ]
    assert types.count("DeviceSeen") == 1


async def test_session_cookie_attributes(harness: Any) -> None:
    r = await harness.client.get("/auth/login")
    q = parse_qs(urlsplit(r.headers["location"]).query)
    harness.router.post("http://kc/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": harness.issuer.token(sub="s1"),
                "refresh_token": "rt",
                "id_token": harness.issuer.token(sub="s1", aud="aurora-bff", nonce=q["nonce"][0]),
                "expires_in": 300,
            },
        )
    )
    cb = await harness.client.get("/auth/callback", params={"code": "c", "state": q["state"][0]})
    cookie = next(
        v for k, v in cb.headers.multi_items() if k == "set-cookie" and v.startswith(COOKIE)
    )
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert cb.headers["location"] == "/app"


async def test_repeated_callback_with_live_session_goes_to_the_app(harness: Any) -> None:
    """A double-submitted sign-in must not strand a signed-in user on a JSON error."""
    await harness.login()
    again = await harness.client.get("/auth/callback", params={"code": "c2", "state": "used"})
    assert again.status_code == 302 and again.headers["location"] == "/app"
    harness.client.cookies.clear()
    stranger = await harness.client.get("/auth/callback", params={"code": "c2", "state": "used"})
    assert stranger.status_code == 401


async def test_wrong_nonce_rejected(harness: Any) -> None:
    r = await harness.client.get("/auth/login")
    q = parse_qs(urlsplit(r.headers["location"]).query)
    harness.router.post("http://kc/token").mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": harness.issuer.token(sub="s1"),
                "refresh_token": "rt",
                "id_token": harness.issuer.token(sub="s1", aud="aurora-bff", nonce="evil"),
                "expires_in": 300,
            },
        )
    )
    cb = await harness.client.get("/auth/callback", params={"code": "c", "state": q["state"][0]})
    assert cb.status_code == 401


async def test_proxy_forwards_with_bearer_and_csrf(harness: Any, echo: Any) -> None:
    await harness.login()
    harness.router.route(host="pc").mock(side_effect=echo)
    r = await harness.client.get("/api/accounts")
    assert r.status_code == 200
    assert r.json()["path"] == "/v1/accounts"
    assert r.json()["auth"].startswith("Bearer ey")
    # Mutation without CSRF → 403; with CSRF → forwarded, Idempotency-Key passed through.
    r = await harness.client.post(
        "/api/transfers", json={"x": 1}, headers={"Idempotency-Key": "k-12345678"}
    )
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"
    csrf = await harness.csrf()
    r = await harness.client.post(
        "/api/transfers",
        json={"x": 1},
        headers={"Idempotency-Key": "k-12345678", "X-CSRF-Token": csrf},
    )
    assert r.status_code == 200
    assert r.json()["idem"] == "k-12345678" and r.json()["body"] == {"x": 1}


async def test_unlisted_paths_and_methods(harness: Any) -> None:
    await harness.login()
    assert (await harness.client.get("/api/internal/anything")).status_code == 404
    assert (await harness.client.get("/api/v1/accounts")).status_code == 404
    assert (await harness.client.delete("/api/accounts")).status_code == 405


async def test_unauthenticated_api_is_401(harness: Any) -> None:
    assert (await harness.client.get("/api/accounts")).status_code == 401


async def test_role_mismatch_is_403(harness: Any) -> None:
    await harness.login(roles=("FRAUD_ANALYST",), username="ana.analyst")
    assert (await harness.client.get("/api/accounts")).status_code == 403


async def test_name_check_rate_limited(harness: Any, echo: Any) -> None:
    await harness.login()
    harness.router.route(host="pc").mock(side_effect=echo)
    csrf = await harness.csrf()
    codes = [
        (
            await harness.client.post(
                "/api/payees/name-check", json={}, headers={"X-CSRF-Token": csrf}
            )
        ).status_code
        for _ in range(21)
    ]
    assert codes[:20] == [200] * 20
    assert codes[20] == 429


async def test_logout_ends_session(harness: Any) -> None:
    await harness.login()
    csrf = await harness.csrf()
    assert (await harness.client.post("/auth/logout")).status_code == 403  # CSRF required
    r = await harness.client.post("/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 204
    assert harness.router.routes[0].called  # Keycloak back-channel logout
    assert (await harness.client.get("/auth/me")).status_code == 401


async def test_idle_timeout(harness: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await harness.login()
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 16 * 60)
    assert (await harness.client.get("/auth/me")).status_code == 401


async def test_security_headers(harness: Any) -> None:
    r = await harness.client.get("/health/live")
    for k in SECURITY_HEADERS:
        assert k in r.headers
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert (
        "unsafe-inline"
        not in r.headers["content-security-policy"].split("script-src")[1].split(";")[0]
    )


def test_open_redirect_protection() -> None:
    assert _safe_return_to("/app/payees", ["CUSTOMER"]) == "/app/payees"
    for bad in ("https://evil.example", "//evil.example", "/\\evil", "javascript:alert(1)", None):
        assert _safe_return_to(bad, ["CUSTOMER"]) == "/app"
    assert _safe_return_to(None, ["FRAUD_ANALYST"]) == "/ops"


def test_truncate_ip() -> None:
    assert truncate_ip("203.0.113.77") == "203.0.113.0"
    assert truncate_ip("2001:db8:1234:5678::1") == "2001:db8:1234::"
    assert truncate_ip("not-an-ip") is None


def test_route_table_is_well_formed() -> None:
    assert match("GET", "/accounts")
    assert match("GET", "/accounts/0198a3b4-1111-7222-8333-444455556666/transactions")
    assert match("GET", "/accounts/../internal") is None
    assert all(r.roles for r in ROUTES)
    keys = [(r.method, r.pattern) for r in ROUTES]
    assert len(keys) == len(set(keys))


async def test_concurrent_requests_refresh_the_token_once(harness: Any, echo: Any) -> None:
    """Keycloak rotates refresh tokens (reuse is rejected). A page fires several API calls at once;
    when the access token is about to expire only one of them may refresh, the rest must reuse
    the new token instead of failing and logging the user out."""
    import asyncio
    import time as _time

    from bff.sessions import COOKIE

    await harness.login()
    sid = harness.client.cookies.get(COOKIE)
    session = await harness.deps.sessions.get(sid)
    session.access_expires_at = _time.time() + 5  # inside the 30 s refresh window
    await harness.deps.sessions.save(sid, session)

    used: set[str] = set()
    calls = 0

    async def token_endpoint(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)  # a real token call yields; let the other requests interleave
        rt = parse_qs(request.content.decode())["refresh_token"][0]
        if rt in used:
            return httpx.Response(400, json={"error": "invalid_grant"})
        used.add(rt)
        return httpx.Response(
            200,
            json={
                "access_token": harness.issuer.token(roles=["CUSTOMER"]),
                "refresh_token": f"{rt}-next",
                "expires_in": 300,
            },
        )

    harness.router.post("http://kc/token").mock(side_effect=token_endpoint)
    harness.router.get("http://pc/v1/accounts").mock(side_effect=echo)
    results = await asyncio.gather(*(harness.client.get("/api/accounts") for _ in range(6)))
    assert [r.status_code for r in results] == [200] * 6
    assert calls == 1
    assert await harness.deps.sessions.get(sid) is not None


def _request(headers: dict[str, str], peer: str = "10.0.0.9") -> Any:
    from starlette.requests import Request

    scope = {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 1234),
    }
    return Request(scope)


def test_client_ip_uses_the_header_the_trusted_proxy_overwrites() -> None:
    from bff.app import _client_ip

    forged = {"x-forwarded-for": "6.6.6.6", "x-vercel-forwarded-for": "203.0.113.7"}
    # Configured: the proxy-set header wins and a client-supplied X-Forwarded-For is ignored.
    assert _client_ip(_request(forged), "x-vercel-forwarded-for") == "203.0.113.7"
    # Configured but absent (a direct hit on the API host): the socket peer, never a forgeable
    # header.
    assert (
        _client_ip(_request({"x-forwarded-for": "6.6.6.6"}), "x-vercel-forwarded-for") == "10.0.0.9"
    )
    # Not configured (local nginx, which sets X-Forwarded-For to the real peer): first entry.
    assert _client_ip(_request({"x-forwarded-for": "198.51.100.4, 10.0.0.2"})) == "198.51.100.4"
    assert _client_ip(_request({})) == "10.0.0.9"


async def test_writes_from_another_origin_are_refused_even_with_a_valid_csrf_token(
    harness: Any, echo: Any
) -> None:
    """The app is same-origin behind a proxy, so there is no CORS: a write whose Origin is not the
    app's own is refused, and the response never carries Access-Control-* headers."""
    await harness.login()
    harness.router.route(host="pc").mock(side_effect=echo)
    headers = {"Idempotency-Key": "k-12345678", "X-CSRF-Token": await harness.csrf()}

    evil = await harness.client.post(
        "/api/transfers", json={"x": 1}, headers={**headers, "Origin": "https://evil.example"}
    )
    assert evil.status_code == 403 and evil.json()["detail"] == "origin not allowed"
    assert "access-control-allow-origin" not in evil.headers

    own = await harness.client.post(
        "/api/transfers", json={"x": 1}, headers={**headers, "Origin": "http://bff"}
    )
    assert own.status_code == 200  # the app's own origin (public_base_url)

    # No Origin header at all (non-browser client): allowed, the CSRF token still applies.
    none = await harness.client.post("/api/transfers", json={"x": 1}, headers=headers)
    assert none.status_code == 200

    # A cross-origin preflight is not answered with permission.
    pre = await harness.client.options(
        "/api/transfers",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in pre.headers


def test_allowed_origins_are_the_app_origin_plus_dev_extras() -> None:
    from bff.settings import BffSettings

    prod = BffSettings(
        env="prod",
        public_base_url="https://aurora.vercel.app/",
        extra_allowed_origins="https://preview.vercel.app, ",
    )
    assert prod.allowed_origins() == {"https://aurora.vercel.app", "https://preview.vercel.app"}
    assert "http://localhost:5173" in BffSettings(env="dev").allowed_origins()
