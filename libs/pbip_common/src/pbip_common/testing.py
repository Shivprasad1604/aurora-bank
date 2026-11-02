"""Test helpers shared by every service: token issuer and database bootstrap.

Not imported by production code paths.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from pbip_common.auth import JwksCache, JwtValidator

PG_IMAGE = "pgvector/pgvector:pg16"
TEST_ISSUER = "http://test-issuer/realms/aurora"
TEST_AUDIENCE = "pbip-services"
SCHEMAS = ("payments", "fraud_ops", "audit", "network", "risk", "intel", "assistant")
APP_PASSWORD = "app-test-pw"  # noqa: S105 — throwaway testcontainer
MIGRATOR_PASSWORD = "migrator-test-pw"  # noqa: S105


class TokenIssuer:
    """Signs RS256 access tokens that a JwtValidator built by `validator()` accepts."""

    def __init__(self) -> None:
        self._key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        jwk = json.loads(RSAAlgorithm.to_jwk(self._key.public_key()))
        jwk.update({"kid": "test-key", "alg": "RS256", "use": "sig"})
        self.jwks = {"keys": [jwk]}

    def validator(self) -> JwtValidator:
        cache = JwksCache("http://unused")
        cache.set_keys(self.jwks)
        return JwtValidator(cache, TEST_ISSUER, TEST_AUDIENCE)

    def token(
        self,
        sub: str | None = None,
        roles: list[str] | tuple[str, ...] = ("CUSTOMER",),
        username: str = "test.user",
        **extra: Any,
    ) -> str:
        now = int(time.time())
        claims = {
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "sub": sub or str(uuid.uuid4()),
            "iat": now,
            "exp": now + 300,
            "preferred_username": username,
            "realm_access": {"roles": list(roles)},
            **extra,
        }
        return jwt.encode(claims, self._key, algorithm="RS256", headers={"kid": "test-key"})

    def headers(
        self,
        sub: str | None = None,
        roles: list[str] | tuple[str, ...] = ("CUSTOMER",),
        **extra: Any,
    ) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(sub, roles, **extra)}"}


def bootstrap_sql(dbname: str) -> list[str]:
    """Same roles, schemas and grants as infra/postgres/init/01-init.sh."""
    stmts = [
        f"CREATE ROLE pbip_migrator LOGIN PASSWORD '{MIGRATOR_PASSWORD}'",
        f"CREATE ROLE pbip_app LOGIN PASSWORD '{APP_PASSWORD}'",
        "CREATE EXTENSION IF NOT EXISTS vector",
        "CREATE EXTENSION IF NOT EXISTS pgcrypto",
        f"GRANT CONNECT ON DATABASE {dbname} TO pbip_app, pbip_migrator",
        f"GRANT CREATE ON DATABASE {dbname} TO pbip_migrator",
    ]
    for s in SCHEMAS:
        stmts += [
            f"CREATE SCHEMA IF NOT EXISTS {s} AUTHORIZATION pbip_migrator",
            f"GRANT USAGE ON SCHEMA {s} TO pbip_app",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE pbip_migrator IN SCHEMA {s} "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pbip_app",
            f"ALTER DEFAULT PRIVILEGES FOR ROLE pbip_migrator IN SCHEMA {s} "
            "GRANT USAGE, SELECT ON SEQUENCES TO pbip_app",
        ]
    return stmts


def asyncpg_url(user: str, password: str, host: str, port: int | str, db: str) -> str:
    return f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db}"
