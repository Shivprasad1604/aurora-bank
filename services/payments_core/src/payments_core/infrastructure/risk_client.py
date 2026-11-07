"""HTTP client for the risk engine with timeout, circuit breaker and the fail-safe policy.

SPEC 13.5: 150 ms timeout; breaker opens after 5 failures in 30 s and half-opens after 15 s.
Any failure yields `failsafe_decision` (never fail open on money), tagged ENGINE_UNAVAILABLE.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import httpx
import structlog
from prometheus_client import Counter, Gauge

from payments_core.domain.risk import RiskBand, RiskDecision, RiskRequest, failsafe_decision

log = structlog.get_logger(__name__)
FAILSAFE = Counter("risk_failsafe_decisions_total", "Fail-safe risk decisions", ["reason"])
BREAKER_STATE = Gauge(
    "risk_circuit_open", "1 when the risk-engine circuit is open", multiprocess_mode="livemax"
)


class CircuitBreaker:
    def __init__(
        self,
        threshold: int = 5,
        window_s: float = 30.0,
        reset_s: float = 15.0,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.threshold, self.window_s, self.reset_s, self._now = threshold, window_s, reset_s, now
        self._failures: list[float] = []
        self._opened_at: float | None = None
        self._trial_in_flight = False

    @property
    def state(self) -> str:
        if self._opened_at is None:
            return "closed"
        return "half_open" if self._now() - self._opened_at >= self.reset_s else "open"

    def allow(self) -> bool:
        s = self.state
        if s == "closed":
            return True
        if s == "half_open" and not self._trial_in_flight:
            self._trial_in_flight = True  # exactly one probe request
            return True
        return False

    def success(self) -> None:
        self._failures.clear()
        self._opened_at = None
        self._trial_in_flight = False
        BREAKER_STATE.set(0)

    def failure(self) -> None:
        now = self._now()
        if self.state == "half_open":
            self._opened_at, self._trial_in_flight = now, False  # probe failed: re-open
            BREAKER_STATE.set(1)
            return
        self._failures = [t for t in self._failures if now - t < self.window_s] + [now]
        if len(self._failures) >= self.threshold:
            self._opened_at = now
            BREAKER_STATE.set(1)


class HttpRiskClient:
    def __init__(
        self,
        base_url: str,
        http: httpx.AsyncClient,
        token: Callable[[], Awaitable[str]],
        timeout_ms: int = 150,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/v1/score"
        self._http = http
        self._token = token
        self._timeout = timeout_ms / 1000
        self.breaker = breaker or CircuitBreaker()

    async def score(self, request: RiskRequest) -> RiskDecision:
        if not self.breaker.allow():
            FAILSAFE.labels("circuit_open").inc()
            return failsafe_decision(request)
        try:
            token = await self._token()  # cached; outside the scoring budget after warm-up
            async with asyncio.timeout(self._timeout):
                resp = await self._http.post(
                    self._url, json=_body(request), headers={"Authorization": f"Bearer {token}"}
                )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
        except Exception as exc:  # timeout, connection error, 5xx, malformed body
            self.breaker.failure()
            reason = "timeout" if isinstance(exc, TimeoutError) else "error"
            FAILSAFE.labels(reason).inc()
            log.warning("risk_engine_unavailable", reason=reason, error=type(exc).__name__)
            return failsafe_decision(request)
        self.breaker.success()
        return RiskDecision(
            UUID(data["assessment_id"]),
            int(data["score"]),
            RiskBand(data["band"]),
            list(data.get("reasons", [])),
            data.get("model_version"),
            data.get("ruleset_version"),
            "ENGINE",
        )


def _body(r: RiskRequest) -> dict[str, Any]:
    return {
        "subject_type": "TRANSFER",
        "subject_id": str(r.subject_id),
        "customer_id": str(r.customer_id),
        "amount": {"amount_minor": r.amount_minor, "currency": r.currency},
        "transfer_type": r.transfer_type,
        "source_account_id": str(r.source_account_id),
        "payee_id": str(r.payee_id) if r.payee_id else None,
        "device_id": r.device_id,
        "city": r.city,
        "ip": r.ip,
        "questionnaire_flag": r.questionnaire_flag,
    }
