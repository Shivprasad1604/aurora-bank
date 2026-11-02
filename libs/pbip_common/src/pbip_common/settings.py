"""Base settings shared by every service. Values come only from the environment."""

from __future__ import annotations

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class CommonSettings(BaseSettings):
    """Settings every service needs. Services subclass and add their own."""

    model_config = SettingsConfigDict(env_file=None, extra="ignore", frozen=True)

    env: Literal["dev", "test", "prod"] = "dev"
    service_name: str = "pbip"
    service_version: str = "0.1.0"
    log_level: str = "INFO"

    database_url: str = "postgresql+asyncpg://pbip:pbip@localhost:5432/pbip"
    redis_url: str = "redis://localhost:6379/0"

    oidc_issuer: str = "http://localhost:8081/realms/aurora"
    oidc_jwks_url: str = "http://localhost:8081/realms/aurora/protocol/openid-connect/certs"
    oidc_audience: str = "pbip-services"

    # Secrets for HMAC pseudonymisation / lookups and envelope encryption.
    hmac_key: SecretStr = SecretStr("dev-only-hmac-key-change-me-0123456789")
    master_key_b64: SecretStr = SecretStr("ZGV2LW9ubHktbWFzdGVyLWtleS0zMi1ieXRlcyEhISE=")

    @property
    def is_prod(self) -> bool:
        return self.env == "prod"
