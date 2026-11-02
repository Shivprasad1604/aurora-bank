"""OIDC Authorization Code + PKCE client for Keycloak (confidential client)."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt
from pbip_common.auth import JwtValidator, Principal
from pbip_common.errors import Unauthorized

from bff.settings import BffSettings


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    )
    return verifier, challenge


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str
    id_token: str
    expires_at: float


class OidcClient:
    def __init__(
        self,
        settings: BffSettings,
        http: httpx.AsyncClient,
        access_validator: JwtValidator,
        id_validator: JwtValidator,
    ) -> None:
        self.s = settings
        self.http = http
        self.access_validator = access_validator
        self.id_validator = id_validator

    @property
    def redirect_uri(self) -> str:
        return f"{self.s.public_base_url}/auth/callback"

    def authorize_url(self, state: str, nonce: str, challenge: str) -> str:
        q = {
            "response_type": "code",
            "client_id": self.s.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": "openid profile",
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{self.s.oidc_auth_url}?{urlencode(q)}"

    def _client_auth(self) -> dict[str, str]:
        return {
            "client_id": self.s.client_id,
            "client_secret": self.s.client_secret.get_secret_value(),
        }

    async def _token(self, data: dict[str, str]) -> TokenSet:
        resp = await self.http.post(self.s.oidc_token_url, data={**data, **self._client_auth()})
        if resp.status_code != 200:
            raise Unauthorized("token request rejected")
        body: dict[str, Any] = resp.json()
        return TokenSet(
            body["access_token"],
            body.get("refresh_token", ""),
            body.get("id_token", ""),
            time.time() + float(body.get("expires_in", 300)),
        )

    async def exchange(self, code: str, verifier: str) -> TokenSet:
        return await self._token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "code_verifier": verifier,
            }
        )

    async def refresh(self, refresh_token: str) -> TokenSet:
        return await self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    async def logout(self, refresh_token: str) -> None:
        """Ends the Keycloak SSO session and revokes the refresh token (back-channel)."""
        with contextlib.suppress(httpx.HTTPError):  # local session is deleted regardless
            await self.http.post(
                self.s.oidc_logout_url, data={"refresh_token": refresh_token, **self._client_auth()}
            )

    def verify(self, tokens: TokenSet, nonce: str | None) -> tuple[Principal, dict[str, Any]]:
        """Validate the ID token (audience = this client, nonce) and the access token."""
        id_principal = self.id_validator.validate(tokens.id_token)
        claims = jwt.decode(tokens.id_token, options={"verify_signature": False})
        if nonce is not None and claims.get("nonce") != nonce:
            raise Unauthorized("nonce mismatch")
        principal = self.access_validator.validate(tokens.access_token)
        if principal.subject != id_principal.subject:
            raise Unauthorized("token subject mismatch")
        return principal, claims
