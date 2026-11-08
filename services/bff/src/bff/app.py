"""BFF application: auth endpoints, session/CSRF enforcement, rate limits, proxy, headers."""

from __future__ import annotations

import asyncio
import hmac
import json
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx
import redis.asyncio as aioredis
import structlog
from fastapi import FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from pbip_common.auth import JwksCache, JwtValidator, Role
from pbip_common.errors import DomainError, Forbidden, NotFound, ServiceUnavailable, Unauthorized
from pbip_common.web import create_app

from bff import __version__
from bff import ratelimit as rl
from bff.login_events import LoginEvents
from bff.oidc import OidcClient, pkce_pair
from bff.routes import Route, match, path_exists
from bff.sessions import COOKIE, DEVICE_COOKIE, Session, SessionStore
from bff.settings import BffSettings, get_settings

log = structlog.get_logger(__name__)

# Refresh the access token when it has less than this left (Keycloak access tokens last 300 s).
REFRESH_WINDOW_S = 30

FORWARD_REQUEST_HEADERS = (
    "content-type",
    "accept",
    "idempotency-key",
    "user-agent",
    "last-event-id",
)
FORWARD_RESPONSE_HEADERS = (
    "content-type",
    "content-disposition",
    "cache-control",
    "x-trace-id",
    "retry-after",
)
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-store",
}


@dataclass
class Deps:
    settings: BffSettings
    redis: Any
    http: httpx.AsyncClient
    sessions: SessionStore
    limiter: rl.RateLimiter
    oidc: OidcClient
    login_events: LoginEvents

    @property
    def upstreams(self) -> dict[str, str]:
        s = self.settings
        return {
            "payments_core": s.payments_core_url,
            "risk_engine": s.risk_engine_url,
            "intelligence": s.intelligence_url,
        }


def build_deps(
    settings: BffSettings,
    redis: Any = None,
    http: httpx.AsyncClient | None = None,
    access_validator: JwtValidator | None = None,
    id_validator: JwtValidator | None = None,
) -> Deps:
    redis = redis or aioredis.from_url(settings.redis_url)
    http = http or httpx.AsyncClient(timeout=settings.upstream_timeout_s)
    jwks = JwksCache(settings.oidc_jwks_url)
    access_validator = access_validator or JwtValidator(
        jwks, settings.oidc_issuer, settings.oidc_audience
    )
    id_validator = id_validator or JwtValidator(jwks, settings.oidc_issuer, settings.client_id)
    return Deps(
        settings,
        redis,
        http,
        SessionStore(redis, settings.session_idle_seconds, settings.session_absolute_seconds),
        rl.RateLimiter(redis),
        OidcClient(settings, http, access_validator, id_validator),
        LoginEvents(redis),
    )


def _client_ip(request: Request, header: str | None = None) -> str | None:
    """The caller's address, for login rate limits and the device/risk context.

    `header` names a header that the **outermost trusted proxy overwrites** (for example
    `x-vercel-forwarded-for` behind Vercel, whose platform replaces it with the real client
    address). Without it, the first `X-Forwarded-For` entry is used, which is only safe when the
    proxy in front discards a client-supplied value (nginx in this repo sets it to `$remote_addr`).
    If the named header is missing the socket peer is used, never a forgeable header.
    """
    if header:
        value = request.headers.get(header)
        if value:
            return value.split(",")[0].strip()
        return request.client.host if request.client else None
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else None


def _safe_return_to(value: str | None, roles: list[str]) -> str:
    """Open-redirect protection: only relative paths inside the SPA areas."""
    if (
        value
        and value.startswith(("/app", "/ops"))
        and not value.startswith("//")
        and "\\" not in value
        and not urlsplit(value).netloc
    ):
        return value
    return "/app" if Role.CUSTOMER.value in roles else "/ops"


def build_app(deps: Deps | None = None) -> FastAPI:
    settings = deps.settings if deps else get_settings()
    holder: dict[str, Deps] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        d = deps or build_deps(settings)
        holder["d"] = d
        app.state.deps = d
        yield
        if deps is None:
            await d.http.aclose()
            await d.redis.aclose()

    async def _redis_ok() -> bool:
        return bool(await holder["d"].redis.ping())

    app = create_app("bff", __version__, {"redis": _redis_ok}, lifespan=lifespan)

    def d_of(request: Request) -> Deps:
        d: Deps = request.app.state.deps
        return d

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            if k == "Cache-Control" and "cache-control" in response.headers:
                continue
            response.headers.setdefault(k, v)
        return response

    def set_cookie(response: Response, name: str, value: str, max_age: int | None) -> None:
        response.set_cookie(
            name,
            value,
            max_age=max_age,
            path="/",
            secure=settings.cookie_secure,
            httponly=True,
            samesite="strict",
        )

    async def current_session(request: Request) -> tuple[str, Session]:
        d = d_of(request)
        sid = request.cookies.get(COOKIE)
        session = await d.sessions.get(sid)
        if session is None or sid is None:
            raise Unauthorized()
        if session.access_expires_at - time.time() < REFRESH_WINDOW_S:
            session = await refresh_tokens(d, sid)
        return sid, session

    async def refresh_tokens(d: Deps, sid: str) -> Session:
        """Single-flight token refresh. Keycloak rotates refresh tokens and rejects reuse, and a
        page fires several API calls at once: if each refreshed, all but one would fail and log the
        user out. One request (any gunicorn worker) refreshes; the others wait for its result."""
        deadline = time.monotonic() + 10
        while True:
            if await d.sessions.try_refresh_lock(sid):
                try:
                    fresh = await d.sessions.get(sid, touch=False)
                    if fresh is None:
                        raise Unauthorized()
                    if fresh.access_expires_at - time.time() >= REFRESH_WINDOW_S:
                        return fresh  # refreshed by another request meanwhile
                    try:
                        tokens = await d.oidc.refresh(fresh.refresh_token)
                    except DomainError:
                        await d.sessions.delete(sid)
                        raise Unauthorized("session expired") from None
                    fresh.access_token, fresh.access_expires_at = (
                        tokens.access_token,
                        tokens.expires_at,
                    )
                    fresh.refresh_token = tokens.refresh_token or fresh.refresh_token
                    await d.sessions.save(sid, fresh)
                    return fresh
                finally:
                    await d.sessions.release_refresh_lock(sid)
            await asyncio.sleep(0.05)
            fresh = await d.sessions.get(sid, touch=False)
            if fresh is None:
                raise Unauthorized()
            if fresh.access_expires_at - time.time() >= REFRESH_WINDOW_S:
                return fresh
            if time.monotonic() > deadline:
                raise Unauthorized("session refresh timed out")

    def check_csrf(request: Request, session: Session) -> None:
        # Defence in depth next to the token: browsers always send Origin on cross-origin writes,
        # so a request from anywhere but the app's own origin is refused. There is no CORS: the
        # browser only ever talks to the app origin, which proxies /api and /auth to this service.
        origin = request.headers.get("origin")
        if origin is not None and origin not in d_of(request).settings.allowed_origins():
            raise Forbidden("origin not allowed")
        token = request.headers.get("x-csrf-token", "")
        if not token or not hmac.compare_digest(token, session.csrf):
            raise Forbidden("missing or invalid CSRF token")

    # ------------------------------------------------------------------ auth
    @app.get("/auth/login", operation_id="login")
    async def login(
        request: Request, return_to: Annotated[str | None, Query(max_length=200)] = None
    ) -> Response:
        d = d_of(request)
        await d.limiter.hit(rl.LOGIN, _client_ip(request, d.settings.client_ip_header) or "unknown")
        state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        verifier, challenge = pkce_pair()
        await d.redis.set(
            f"bff:auth:{state}",
            json.dumps({"verifier": verifier, "nonce": nonce, "return_to": return_to}),
            ex=600,
        )
        response = RedirectResponse(d.oidc.authorize_url(state, nonce, challenge), status_code=302)
        if not request.cookies.get(DEVICE_COOKIE):
            set_cookie(response, DEVICE_COOKIE, secrets.token_urlsafe(18), 400 * 86400)
        return response

    @app.get("/auth/callback", operation_id="callback")
    async def callback(
        request: Request,
        code: Annotated[str, Query(max_length=4096)],
        state: Annotated[str, Query(max_length=200)],
    ) -> Response:
        d = d_of(request)
        raw = await d.redis.getdel(f"bff:auth:{state}")
        if raw is None:
            # A browser can deliver the same callback twice (double-submitted code form, retry).
            # The state is single-use, so the second request is refused; but someone who already
            # holds a live session just goes on to the app instead of seeing an error page.
            sid = request.cookies.get(COOKIE)
            existing = await d.sessions.get(sid, touch=False) if sid else None
            if existing is not None:
                return RedirectResponse(_safe_return_to(None, existing.roles), 302)
            raise Unauthorized("login expired or invalid state; please sign in again")
        pending = json.loads(raw)
        tokens = await d.oidc.exchange(code, pending["verifier"])
        principal, claims = d.oidc.verify(tokens, pending["nonce"])
        roles = sorted(r.value for r in principal.roles)
        device_id = request.cookies.get(DEVICE_COOKIE)
        session = Session(
            sub=principal.subject,
            username=principal.username,
            display_name=str(claims.get("name") or principal.username),
            roles=roles,
            access_token=tokens.access_token,
            refresh_token=tokens.refresh_token,
            access_expires_at=tokens.expires_at,
            id_token=tokens.id_token,
            device_id=device_id,
        )
        old_sid = request.cookies.get(COOKIE)
        if old_sid:
            await d.sessions.delete(old_sid)
        sid = await d.sessions.create(session)
        ip = _client_ip(request, d.settings.client_ip_header)
        city = request.headers.get("x-client-city")
        await d.login_events.publish(
            "LoginSucceeded",
            sub=principal.subject,
            username=principal.username,
            device_id=device_id,
            city=city,
            ip=ip,
        )
        if device_id and await d.login_events.device_seen(principal.subject, device_id):
            await d.login_events.publish(
                "DeviceSeen",
                sub=principal.subject,
                username=principal.username,
                device_id=device_id,
                city=city,
                ip=ip,
            )
        response = RedirectResponse(_safe_return_to(pending.get("return_to"), roles), 302)
        set_cookie(response, COOKIE, sid, None)
        return response

    @app.post("/auth/logout", status_code=204, operation_id="logout")
    async def logout(request: Request) -> Response:
        d = d_of(request)
        sid, session = await current_session(request)
        check_csrf(request, session)
        await d.oidc.logout(session.refresh_token)
        await d.sessions.delete(sid)
        response = Response(status_code=204)
        response.delete_cookie(
            COOKIE, path="/", secure=settings.cookie_secure, httponly=True, samesite="strict"
        )
        return response

    @app.get("/auth/me", operation_id="me")
    async def me(request: Request) -> dict[str, Any]:
        _, s = await current_session(request)
        return {
            "username": s.username,
            "display_name": s.display_name,
            "roles": s.roles,
            "csrf_token": s.csrf,
            "customer_id": s.sub if "CUSTOMER" in s.roles else None,
            "session_expires_in": int(settings.session_idle_seconds),
        }

    # ------------------------------------------------------------------ proxy
    async def forward(
        request: Request, route: Route, params: dict[str, str], session: Session
    ) -> Response:
        d = d_of(request)
        url = d.upstreams[route.service] + route.upstream.format(**params)
        headers = {k: v for k, v in request.headers.items() if k.lower() in FORWARD_REQUEST_HEADERS}
        headers["authorization"] = f"Bearer {session.access_token}"
        headers["x-trace-id"] = getattr(request.state, "trace_id", "")
        if session.device_id:
            headers["x-device-id"] = session.device_id
        ip = _client_ip(request, d.settings.client_ip_header)
        if ip:
            headers["x-client-ip"] = ip
        if city := request.headers.get("x-client-city"):
            headers["x-client-city"] = city[:60]
        body = await request.body()
        req = d.http.build_request(
            request.method, url, params=request.query_params, headers=headers, content=body or None
        )
        try:
            upstream = await d.http.send(req, stream=route.stream)
        except httpx.HTTPError as exc:
            log.warning("upstream_unavailable", service=route.service, error=type(exc).__name__)
            raise ServiceUnavailable(f"{route.service} is unavailable") from exc
        out_headers = {
            k: v for k, v in upstream.headers.items() if k.lower() in FORWARD_RESPONSE_HEADERS
        }
        if route.stream and upstream.status_code == 200:

            async def relay() -> AsyncIterator[bytes]:
                try:
                    async for chunk in upstream.aiter_raw():
                        yield chunk
                finally:
                    await upstream.aclose()

            out_headers["x-accel-buffering"] = "no"
            return StreamingResponse(
                relay(),
                status_code=200,
                headers=out_headers,
                media_type=upstream.headers.get("content-type"),
            )
        content = await upstream.aread() if route.stream else upstream.content
        if route.stream:
            await upstream.aclose()
        return Response(content, status_code=upstream.status_code, headers=out_headers)

    @app.api_route(
        "/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE"], include_in_schema=False
    )
    async def api(request: Request, path: str) -> Response:
        d = d_of(request)
        found = match(request.method, "/" + path)
        if found is None:
            if path_exists("/" + path):
                return JSONResponse(
                    {
                        "code": "METHOD_NOT_ALLOWED",
                        "status": 405,
                        "title": "Method not allowed",
                        "type": "about:blank",
                    },
                    status_code=405,
                    media_type="application/problem+json",
                )
            raise NotFound()
        route, params = found
        _, session = await current_session(request)
        if not set(route.roles) & set(session.roles):
            raise Forbidden()
        if route.mutation:
            check_csrf(request, session)
        for limit in (*route.limits, rl.DEFAULT):
            await d.limiter.hit(limit, session.sub)
        return await forward(request, route, params, session)

    return app
