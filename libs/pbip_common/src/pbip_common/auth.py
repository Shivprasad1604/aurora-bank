"""Authenticated principal and JWT validation.

Services trust only a signed access token from Keycloak (forwarded by the BFF, or a
client-credentials token for workers). Validation pins the algorithm list, so
`alg=none` and HS/RS confusion attacks are rejected before any claim is read.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

import httpx
import jwt
from jwt import PyJWK

from pbip_common.errors import Forbidden, Unauthorized


class Role(StrEnum):
    CUSTOMER = "CUSTOMER"
    FRAUD_ANALYST = "FRAUD_ANALYST"
    FRAUD_SUPERVISOR = "FRAUD_SUPERVISOR"
    DATA_ANALYST = "DATA_ANALYST"
    COMPLIANCE_OFFICER = "COMPLIANCE_OFFICER"
    SERVICE = "SERVICE"  # machine identity (workers, service-to-service)


STAFF_ROLES = frozenset(
    {Role.FRAUD_ANALYST, Role.FRAUD_SUPERVISOR, Role.DATA_ANALYST, Role.COMPLIANCE_OFFICER}
)


@dataclass(frozen=True, slots=True)
class Principal:
    """Who is calling. `subject` is the Keycloak `sub`; ids are resolved per service."""

    subject: str
    roles: frozenset[Role]
    username: str = ""
    session_id: str | None = None
    device_id: str | None = None
    ip: str | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)

    def has(self, *roles: Role) -> bool:
        return any(r in self.roles for r in roles)

    def require(self, *roles: Role) -> None:
        """Raise Forbidden unless the principal holds at least one of `roles`."""
        if not self.has(*roles):
            raise Forbidden()

    @property
    def is_customer(self) -> bool:
        return Role.CUSTOMER in self.roles

    @property
    def is_staff(self) -> bool:
        return bool(self.roles & STAFF_ROLES)


ALLOWED_ALGS = ["RS256", "ES256"]


class JwksCache:
    """Fetches and caches the issuer's JWKS; refreshes on unknown `kid` (key rotation)."""

    def __init__(self, url: str, ttl_seconds: int = 600, client: httpx.Client | None = None):
        self._url = url
        self._ttl = ttl_seconds
        self._client = client
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at = 0.0

    def set_keys(self, jwks: dict[str, Any]) -> None:
        keys: dict[str, PyJWK] = {}
        for k in jwks.get("keys", []):
            # Keycloak also publishes encryption keys (use=enc, RSA-OAEP); only signing keys count.
            if "kid" not in k or k.get("use", "sig") != "sig":
                continue
            if k.get("alg") and k["alg"] not in ALLOWED_ALGS:
                continue
            keys[k["kid"]] = PyJWK(k)
        self._keys = keys
        self._fetched_at = time.monotonic()

    def _refresh(self) -> None:
        client = self._client or httpx.Client(timeout=3.0)
        resp = client.get(self._url)
        resp.raise_for_status()
        self.set_keys(resp.json())

    def warm(self) -> None:
        """Fetch keys at start-up so the first request doesn't block the event loop."""
        with contextlib.suppress(httpx.HTTPError):  # else fetched lazily on first use
            self._refresh()

    def get(self, kid: str) -> PyJWK:
        stale = time.monotonic() - self._fetched_at > self._ttl
        if kid not in self._keys or stale:
            try:
                self._refresh()
            except httpx.HTTPError as exc:
                if kid not in self._keys:
                    raise Unauthorized("signing keys unavailable") from exc
        key = self._keys.get(kid)
        if key is None:
            raise Unauthorized("unknown signing key")
        return key


class JwtValidator:
    """Validate a bearer token and build a Principal."""

    def __init__(self, jwks: JwksCache, issuer: str, audience: str, leeway: int = 30) -> None:
        self._jwks = jwks
        self._issuer = issuer
        self._audience = audience
        self._leeway = leeway

    def warm(self) -> None:
        self._jwks.warm()

    def validate(self, token: str) -> Principal:
        return principal_from_claims(self.validate_claims(token))

    def validate_claims(self, token: str) -> dict[str, Any]:
        """Verify signature, algorithm, issuer, audience and expiry; return the verified claims."""
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise Unauthorized("malformed token") from exc
        if header.get("alg") not in ALLOWED_ALGS:
            raise Unauthorized("unsupported token algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str):
            raise Unauthorized("missing key id")
        key = self._jwks.get(kid)
        try:
            claims = jwt.decode(
                token,
                key=key.key,
                algorithms=ALLOWED_ALGS,
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": ["exp", "iat", "iss", "sub"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise Unauthorized("token expired") from exc
        except jwt.PyJWTError as exc:
            raise Unauthorized("invalid token") from exc
        return dict(claims)


def principal_from_claims(claims: dict[str, Any]) -> Principal:
    """Map Keycloak claims (`realm_access.roles`) to a Principal, ignoring unknown roles."""
    raw_roles: list[str] = list(claims.get("realm_access", {}).get("roles", []))
    raw_roles += list(claims.get("roles", []))
    roles = frozenset(Role(r) for r in raw_roles if r in Role.__members__)
    scopes = frozenset(str(claims.get("scope", "")).split())
    return Principal(
        subject=str(claims["sub"]),
        roles=roles,
        username=str(claims.get("preferred_username", "")),
        session_id=claims.get("sid"),
        scopes=scopes,
    )
