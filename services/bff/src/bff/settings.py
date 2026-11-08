from __future__ import annotations

from functools import lru_cache

from pbip_common.settings import CommonSettings
from pydantic import SecretStr


class BffSettings(CommonSettings):
    service_name: str = "bff"
    public_base_url: str = "http://localhost:8000"
    client_id: str = "aurora-bff"
    client_secret: SecretStr = SecretStr("change-me-bff-secret")
    # Browser-facing authorization endpoint vs. back-channel endpoints inside the network.
    oidc_auth_url: str = "http://localhost:8081/realms/aurora/protocol/openid-connect/auth"
    oidc_token_url: str = "http://localhost:8081/realms/aurora/protocol/openid-connect/token"  # noqa: S105 — a URL
    oidc_logout_url: str = "http://localhost:8081/realms/aurora/protocol/openid-connect/logout"
    workers_client_id: str = "pbip-workers"
    workers_client_secret: SecretStr = SecretStr("change-me-workers-secret")
    keycloak_admin_events_url: str = "http://localhost:8081/admin/realms/aurora/events"
    session_idle_seconds: int = 15 * 60
    session_absolute_seconds: int = 8 * 3600
    cookie_secure: bool = True
    # Header the outermost trusted proxy overwrites with the real client IP (e.g. Vercel sets
    # x-vercel-forwarded-for). Empty: use the first X-Forwarded-For entry (local nginx).
    client_ip_header: str | None = None
    # Extra browser origins allowed to make state-changing requests, comma separated. The app's
    # own origin (public_base_url) is always allowed; in dev the local app and Vite are too.
    extra_allowed_origins: str = ""
    payments_core_url: str = "http://localhost:8001"
    risk_engine_url: str = "http://localhost:8002"
    intelligence_url: str = "http://localhost:8003"
    upstream_timeout_s: float = 15.0

    def allowed_origins(self) -> frozenset[str]:
        """Origins whose browsers may send state-changing requests (see `check_csrf`)."""
        origins = {self.public_base_url.rstrip("/")}
        origins |= {
            o.strip().rstrip("/") for o in self.extra_allowed_origins.split(",") if o.strip()
        }
        if self.env in ("dev", "test"):
            origins |= {"http://localhost:8000", "http://localhost:5173", "http://127.0.0.1:8000"}
        return frozenset(origins)


@lru_cache(maxsize=1)
def get_settings() -> BffSettings:
    return BffSettings()
