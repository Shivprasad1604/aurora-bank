"""Publishes `identity.logins` events.

The BFF has no database, so there is no outbox: it XADDs directly (ADR 0005). A lost login
event degrades a fraud feature briefly; it never moves money.
"""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime
from typing import Any

import structlog
from pbip_common.events import EventEnvelope, Streams, Subject
from pbip_common.outbox import STREAM_MAXLEN

log = structlog.get_logger(__name__)


def truncate_ip(ip: str | None) -> str | None:
    """IPv4 → /24, IPv6 → /48 (data minimisation)."""
    if not ip:
        return None
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    prefix = 24 if addr.version == 4 else 48
    return str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False).network_address)


class LoginEvents:
    def __init__(self, redis: Any) -> None:
        self._r = redis

    async def publish(
        self,
        event_type: str,
        *,
        sub: str | None,
        username: str,
        device_id: str | None,
        city: str | None,
        ip: str | None,
        occurred_at: datetime | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        when = occurred_at or datetime.now(UTC)
        env = EventEnvelope(
            event_type=event_type,
            occurred_at=when,
            producer="bff",
            trace_id=structlog.contextvars.get_contextvars().get("trace_id"),
            subject=Subject(customer_id=sub),
            payload={
                "keycloak_sub": sub,
                "username": username,
                "device_id": device_id,
                "city": city,
                "ip_truncated": truncate_ip(ip),
                "occurred_at": when.isoformat(),
                **(extra or {}),
            },
        )
        try:
            await self._r.xadd(
                Streams.LOGINS, env.to_stream_fields(), maxlen=STREAM_MAXLEN, approximate=True
            )
        except Exception:
            log.warning("login_event_publish_failed", event_type=event_type)

    async def device_seen(self, sub: str, device_id: str) -> bool:
        """True if this device is new for the user."""
        added = await self._r.sadd(f"bff:devices:{sub}", device_id)
        return bool(added)
