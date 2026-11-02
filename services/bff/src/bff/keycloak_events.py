"""Polls Keycloak login events and publishes LoginFailed / PasswordChanged.

Failed passwords and OTPs never reach the BFF (they happen on Keycloak's pages), so this
worker reads the realm event store with the workers' service account (`view-events`).
Run: `python -m bff.keycloak_events`.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import httpx
import redis.asyncio as aioredis
import structlog
from pbip_common.logging import configure_logging

from bff import __version__
from bff.login_events import LoginEvents
from bff.settings import BffSettings, get_settings

log = structlog.get_logger(__name__)
WATERMARK = "bff:kc-events:watermark"
SEEN = "bff:kc-events:seen"
Param = tuple[str, str | int | float | bool | None]
TYPES = {
    "LOGIN_ERROR": "LoginFailed",
    "UPDATE_PASSWORD": "PasswordChanged",
    "UPDATE_CREDENTIAL": "PasswordChanged",
}


async def _token(http: httpx.AsyncClient, s: BffSettings) -> str:
    resp = await http.post(
        s.oidc_token_url,
        data={
            "grant_type": "client_credentials",
            "client_id": s.workers_client_id,
            "client_secret": s.workers_client_secret.get_secret_value(),
        },
    )
    resp.raise_for_status()
    return str(resp.json()["access_token"])


async def poll_once(
    http: httpx.AsyncClient, redis: Any, s: BffSettings, events: LoginEvents
) -> int:
    token = await _token(http, s)
    since = int(await redis.get(WATERMARK) or 0)
    params: list[Param] = [("type", t) for t in TYPES]
    params.append(("max", "500"))
    resp = await http.get(
        s.keycloak_admin_events_url,
        headers={"Authorization": f"Bearer {token}"},
        params=params,
    )
    resp.raise_for_status()
    published = 0
    newest = since
    for ev in sorted(resp.json(), key=lambda e: e.get("time", 0)):
        t = int(ev.get("time", 0))
        key = ev.get("id") or f"{t}:{ev.get('userId')}:{ev.get('type')}"
        if t < since or not await redis.sadd(SEEN, key):
            continue
        details: dict[str, Any] = ev.get("details") or {}
        if ev.get("type") == "UPDATE_CREDENTIAL" and details.get("credential_type") != "password":
            continue
        await events.publish(
            TYPES[ev["type"]],
            sub=ev.get("userId"),
            username=str(details.get("username", "")),
            device_id=None,
            city=None,
            ip=ev.get("ipAddress"),
            occurred_at=datetime.fromtimestamp(t / 1000, UTC),
            extra={"error": ev.get("error")},
        )
        published += 1
        newest = max(newest, t)
    await redis.set(WATERMARK, newest)
    await redis.expire(SEEN, 7 * 86400)
    return published


async def main() -> None:
    s = get_settings()
    configure_logging("bff-keycloak-events", __version__, s.log_level)
    redis = aioredis.from_url(s.redis_url)
    events = LoginEvents(redis)
    async with httpx.AsyncClient(timeout=10) as http:
        while True:
            try:
                n = await poll_once(http, redis, s, events)
                if n:
                    log.info("keycloak_events_published", count=n)
            except Exception:
                log.exception("keycloak_events_poll_failed")
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
