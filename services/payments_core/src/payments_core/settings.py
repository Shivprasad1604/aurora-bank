"""payments_core settings (environment only)."""

from __future__ import annotations

from functools import lru_cache

from pbip_common.settings import CommonSettings
from pydantic import SecretStr


class PaymentsSettings(CommonSettings):
    service_name: str = "payments_core"
    db_pool_size: int = 20
    db_max_overflow: int = 20
    otp_pepper: SecretStr = SecretStr("dev-only-otp-pepper")
    network_callback_secret: SecretStr = SecretStr("dev-only-network-callback-secret")
    risk_engine_url: str = "http://localhost:8002"
    risk_timeout_ms: int = 150
    risk_client: str = "http"  # http | fake (tests/dev without a risk engine)
    mock_network_url: str = "http://localhost:8001/mock-network/v1"
    public_callback_base: str = "http://localhost:8001"
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_from: str = "Aurora Bank <no-reply@aurora.example>"
    worker_client_id: str = "pbip-workers"
    worker_client_secret: SecretStr = SecretStr("change-me-workers-secret")
    oidc_token_url: str = "http://localhost:8081/realms/aurora/protocol/openid-connect/token"  # noqa: S105 — a URL
    idempotency_ttl_hours: int = 24
    hold_ttl_days: int = 7


@lru_cache(maxsize=1)
def get_settings() -> PaymentsSettings:
    return PaymentsSettings()
