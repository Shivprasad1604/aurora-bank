"""Adapters for the gateway ports: HTTP network client, SMTP mailer, Redis pub/sub, dev inbox,
and the deterministic fake risk client used until the risk engine exists (Phase 3)."""

from __future__ import annotations

import asyncio
import json
import smtplib
import time
from collections.abc import Callable
from email.message import EmailMessage
from typing import Any

import httpx
import structlog
from pbip_common.ids import uuid7
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from payments_core.domain.gateways import NetworkPaymentStatus
from payments_core.domain.risk import RiskBand, RiskDecision, RiskRequest, band_for

log = structlog.get_logger(__name__)


class HttpNetworkGateway:
    """Calls the mock interbank network over HTTP, like a real external system."""

    def __init__(
        self, base_url: str, http: httpx.AsyncClient, token: Callable[[], Any], callback_url: str
    ) -> None:
        self._base = base_url.rstrip("/")
        self._http = http
        self._token = token
        self._callback = callback_url

    async def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {await self._token()}"}

    async def name_lookup(self, bank_code: str, account_number: str) -> str | None:
        resp = await self._http.post(
            f"{self._base}/name-lookup",
            timeout=3.0,
            headers=await self._headers(),
            json={"bank_code": bank_code, "account_number": account_number},
        )
        resp.raise_for_status()
        body = resp.json()
        return str(body["holder_name"]) if body.get("found") else None

    async def submit(
        self,
        originator_ref: str,
        amount_minor: int,
        currency: str,
        bank_code: str,
        account_number: str,
    ) -> str:
        # Idempotent on originator_ref, so retrying a timed-out submit is safe.
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=0.2, max=2),
            retry=retry_if_exception_type(httpx.TransportError),
            reraise=True,
        ):
            with attempt:
                resp = await self._http.post(
                    f"{self._base}/payments",
                    timeout=5.0,
                    headers={**await self._headers(), "Idempotency-Key": originator_ref},
                    json={
                        "originator_ref": originator_ref,
                        "amount": {"amount_minor": amount_minor, "currency": currency},
                        "bank_code": bank_code,
                        "account_number": account_number,
                        "callback_url": self._callback,
                    },
                )
                resp.raise_for_status()
        return str(resp.json()["network_ref"])

    async def status(self, network_ref: str) -> NetworkPaymentStatus | None:
        resp = await self._http.get(
            f"{self._base}/payments/{network_ref}", timeout=3.0, headers=await self._headers()
        )
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        b = resp.json()
        return NetworkPaymentStatus(b["network_ref"], b["status"], b.get("reject_reason"))


class ServiceTokenProvider:
    """Client-credentials token for service-to-service calls, cached until near expiry."""

    def __init__(
        self, http: httpx.AsyncClient, token_url: str, client_id: str, secret: str
    ) -> None:
        self._http, self._url, self._id, self._secret = http, token_url, client_id, secret
        self._token: str | None = None
        self._exp = 0.0
        self._lock = asyncio.Lock()

    async def __call__(self) -> str:
        async with self._lock:
            if self._token is None or time.time() > self._exp - 30:
                resp = await self._http.post(
                    self._url,
                    data={
                        "grant_type": "client_credentials",
                        "client_id": self._id,
                        "client_secret": self._secret,
                    },
                    timeout=5.0,
                )
                resp.raise_for_status()
                body = resp.json()
                self._token, self._exp = body["access_token"], time.time() + body["expires_in"]
            return self._token


class SmtpMailer:
    """Mock email via Mailpit (SPEC 3.2: no real email)."""

    def __init__(self, host: str, port: int, sender: str) -> None:
        self._host, self._port, self._sender = host, port, sender

    def _send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self._sender, to, subject
        msg.set_content(body)
        with smtplib.SMTP(self._host, self._port, timeout=5) as s:
            s.send_message(msg)

    async def send(self, to: str, subject: str, body: str) -> None:
        try:
            await asyncio.to_thread(self._send, to, subject, body)
        except OSError:
            log.warning("email_send_failed", subject=subject)


class NullMailer:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str, str]] = []

    async def send(self, to: str, subject: str, body: str) -> None:
        self.sent.append((to, subject, body))


class RedisStatusPublisher:
    def __init__(self, redis: Any) -> None:
        self._r = redis

    async def publish(self, transfer_id: str, payload: dict[str, Any]) -> None:
        await self._r.publish(f"transfer:{transfer_id}", json.dumps(payload, default=str))


class RedisDevOtpInbox:
    """Stores the last few OTPs per customer for 5 minutes — wired only when ENV=dev."""

    def __init__(self, redis: Any) -> None:
        self._r = redis

    async def put(self, customer_id: str, purpose: str, code: str) -> None:
        key = f"dev:otp:{customer_id}"
        await self._r.lpush(key, json.dumps({"purpose": purpose, "code": code, "at": time.time()}))
        await self._r.ltrim(key, 0, 4)
        await self._r.expire(key, 300)

    async def list(self, customer_id: str) -> list[dict[str, Any]]:
        return [json.loads(x) for x in await self._r.lrange(f"dev:otp:{customer_id}", 0, 4)]


class NullDevOtpInbox:
    async def put(self, customer_id: str, purpose: str, code: str) -> None:
        return None

    async def list(self, customer_id: str) -> list[dict[str, Any]]:
        return []


class FakeRiskClient:
    """Deterministic stand-in for the risk engine (Phase 2). `rule` maps a request to a score."""

    def __init__(self, rule: Callable[[RiskRequest], int] | None = None) -> None:
        self.rule = rule or (lambda r: 0)
        self.calls: list[RiskRequest] = []

    async def score(self, request: RiskRequest) -> RiskDecision:
        self.calls.append(request)
        score = max(0, min(1000, self.rule(request)))
        band = RiskBand.HOLD if request.questionnaire_flag and score < 600 else band_for(score)
        reasons = [{"code": "FAKE", "text": "Deterministic test decision"}] if score else []
        return RiskDecision(uuid7(), score, band, reasons, None, 0, "ENGINE")
