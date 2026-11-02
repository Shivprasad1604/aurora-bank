"""Ports for systems outside the database: interbank network, email, live status, dev inbox."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class NetworkPaymentStatus:
    network_ref: str
    status: str  # RECEIVED | SETTLED | REJECTED
    reject_reason: str | None = None


class NetworkGateway(Protocol):
    async def name_lookup(self, bank_code: str, account_number: str) -> str | None:
        """Account holder name at the receiving bank, or None if the account is unknown."""
        ...

    async def submit(
        self,
        originator_ref: str,
        amount_minor: int,
        currency: str,
        bank_code: str,
        account_number: str,
    ) -> str:
        """Submit a payment; returns the network reference. Idempotent on originator_ref."""
        ...

    async def status(self, network_ref: str) -> NetworkPaymentStatus | None: ...


class Mailer(Protocol):
    async def send(self, to: str, subject: str, body: str) -> None: ...


class StatusPublisher(Protocol):
    async def publish(self, transfer_id: str, payload: dict[str, Any]) -> None: ...


class DevOtpInbox(Protocol):
    """ENV=dev only: lets the demo show OTPs without real email. A no-op elsewhere."""

    async def put(self, customer_id: str, purpose: str, code: str) -> None: ...

    async def list(self, customer_id: str) -> list[dict[str, Any]]: ...
