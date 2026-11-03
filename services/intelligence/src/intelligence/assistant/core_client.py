"""Read access to payments_core on behalf of the signed-in customer.

The caller's own access token is forwarded, so payments_core resolves the customer and scopes
every row itself (other customers' objects are 404). The assistant never chooses a customer.
"""

from __future__ import annotations

import time
from typing import Any, Protocol

import httpx
import structlog

log = structlog.get_logger(__name__)


class CoreUnavailable(Exception):
    """payments_core could not answer (timeout, 5xx or open circuit)."""


class CoreReader(Protocol):
    async def accounts(self, token: str) -> list[dict[str, Any]]: ...

    async def transactions(
        self, token: str, account_id: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]: ...

    async def alerts(self, token: str) -> list[dict[str, Any]]: ...

    async def transfers(self, token: str, limit: int = 10) -> list[dict[str, Any]]: ...


class _Breaker:
    def __init__(self, threshold: int = 5, reset_s: float = 30.0) -> None:
        self.failures = 0
        self.opened_at = 0.0
        self.threshold = threshold
        self.reset_s = reset_s

    def allow(self) -> bool:
        return self.failures < self.threshold or time.monotonic() - self.opened_at > self.reset_s

    def ok(self) -> None:
        self.failures = 0

    def fail(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.opened_at = time.monotonic()


class HttpCoreClient:
    """GETs only (idempotent), 3 s timeout, one retry, circuit breaker."""

    def __init__(self, base_url: str, client: httpx.AsyncClient | None = None) -> None:
        self._base = base_url.rstrip("/")
        self._http = client or httpx.AsyncClient(timeout=3.0)
        self._breaker = _Breaker()

    async def _get(self, token: str, path: str, params: dict[str, Any] | None = None) -> Any:
        if not self._breaker.allow():
            raise CoreUnavailable("circuit open")
        last: Exception | None = None
        for _ in range(2):
            try:
                r = await self._http.get(
                    self._base + path,
                    params=params,
                    headers={"Authorization": f"Bearer {token}"},
                )
                if r.status_code >= 500:
                    raise CoreUnavailable(f"status {r.status_code}")
                r.raise_for_status()
                self._breaker.ok()
                return r.json()
            except (httpx.TransportError, CoreUnavailable) as exc:
                last = exc
        self._breaker.fail()
        log.warning("core_unavailable", path=path, error=str(last))
        raise CoreUnavailable(str(last))

    async def accounts(self, token: str) -> list[dict[str, Any]]:
        return list((await self._get(token, "/v1/accounts"))["items"])

    async def transactions(
        self, token: str, account_id: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        body = await self._get(token, f"/v1/accounts/{account_id}/transactions", params)
        return list(body["items"])

    async def alerts(self, token: str) -> list[dict[str, Any]]:
        return list((await self._get(token, "/v1/alerts"))["items"])

    async def transfers(self, token: str, limit: int = 10) -> list[dict[str, Any]]:
        return list((await self._get(token, "/v1/transfers", {"limit": limit}))["items"])
