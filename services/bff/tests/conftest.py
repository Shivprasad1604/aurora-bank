"""BFF test harness: fakeredis, fake Keycloak token endpoint (respx), real ASGI app."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

import fakeredis.aioredis
import httpx
import pytest
import respx
from bff.app import Deps, build_app, build_deps
from bff.sessions import COOKIE
from bff.settings import BffSettings
from pbip_common.auth import JwksCache, JwtValidator
from pbip_common.testing import TEST_ISSUER, TokenIssuer

TOKEN_URL = "http://kc/token"
UPSTREAMS = {"payments_core": "http://pc", "risk_engine": "http://re", "intelligence": "http://in"}


@dataclass
class Harness:
    client: httpx.AsyncClient
    deps: Deps
    issuer: TokenIssuer
    router: respx.MockRouter
    redis: Any

    async def login(
        self,
        sub: str = "11111111-1111-7111-8111-111111111111",
        roles: tuple[str, ...] = ("CUSTOMER",),
        username: str = "asha.verma",
    ) -> str:
        """Run the real /auth/login → /auth/callback flow against the fake Keycloak."""
        r = await self.client.get("/auth/login", params={"return_to": "/app/payees"})
        assert r.status_code == 302
        q = parse_qs(urlsplit(r.headers["location"]).query)
        state, nonce = q["state"][0], q["nonce"][0]
        access = self.issuer.token(sub=sub, roles=list(roles), username=username)
        id_token = self.issuer.token(
            sub=sub,
            roles=list(roles),
            username=username,
            aud="aurora-bff",
            nonce=nonce,
            name="Asha Verma",
        )
        self.router.post(TOKEN_URL).mock(
            return_value=httpx.Response(
                200,
                json={
                    "access_token": access,
                    "refresh_token": "rt-" + sub,
                    "id_token": id_token,
                    "expires_in": 300,
                },
            )
        )
        cb = await self.client.get("/auth/callback", params={"code": "c0de", "state": state})
        assert cb.status_code == 302, cb.text
        sid = cb.cookies.get(COOKIE)  # the client's cookie jar keeps it for later requests
        assert sid
        return sid

    async def csrf(self) -> str:
        return str((await self.client.get("/auth/me")).json()["csrf_token"])


@pytest.fixture
async def harness() -> AsyncIterator[Harness]:
    issuer = TokenIssuer()
    settings = BffSettings(
        env="test",
        cookie_secure=False,
        public_base_url="http://bff",
        oidc_issuer=TEST_ISSUER,
        oidc_token_url=TOKEN_URL,
        oidc_logout_url="http://kc/logout",
        oidc_auth_url="http://kc/auth",
        payments_core_url=UPSTREAMS["payments_core"],
        risk_engine_url=UPSTREAMS["risk_engine"],
        intelligence_url=UPSTREAMS["intelligence"],
    )
    redis = fakeredis.aioredis.FakeRedis()
    cache = JwksCache("http://unused")
    cache.set_keys(issuer.jwks)
    with respx.mock(assert_all_called=False) as router:
        router.post("http://kc/logout").mock(return_value=httpx.Response(204))
        http = httpx.AsyncClient()
        deps = build_deps(
            settings,
            redis=redis,
            http=http,
            access_validator=issuer.validator(),
            id_validator=JwtValidator(cache, TEST_ISSUER, "aurora-bff"),
        )
        app = build_app(deps)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://bff"
            ) as client,
        ):
            yield Harness(client, deps, issuer, router, redis)
        await http.aclose()


@pytest.fixture
def echo() -> Any:
    return upstream_echo


def upstream_echo(request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "method": request.method,
            "path": request.url.path,
            "query": str(request.url.query),
            "auth": request.headers.get("authorization", ""),
            "idem": request.headers.get("idempotency-key"),
            "body": json.loads(request.content) if request.content else None,
            "ts": time.time(),
        },
    )
