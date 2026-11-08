"""Server-side sessions in Redis. The cookie carries only an opaque random id."""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import asdict, dataclass, field
from typing import Any

COOKIE = "__Host-aurora_sid"
DEVICE_COOKIE = "__Host-aurora_did"
_PREFIX = "bff:sess:"


@dataclass
class Session:
    sub: str
    username: str
    display_name: str
    roles: list[str]
    access_token: str
    refresh_token: str
    access_expires_at: float
    id_token: str
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    created_at: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    device_id: str | None = None


class SessionStore:
    def __init__(self, redis: Any, idle_seconds: int, absolute_seconds: int) -> None:
        self._r = redis
        self._idle = idle_seconds
        self._absolute = absolute_seconds

    async def create(self, session: Session) -> str:
        """Always a fresh id after login (prevents session fixation)."""
        sid = secrets.token_urlsafe(32)
        await self._r.set(_PREFIX + sid, json.dumps(asdict(session)), ex=self._idle)
        return sid

    async def get(self, sid: str | None, *, touch: bool = True) -> Session | None:
        if not sid or len(sid) > 100:
            return None
        raw = await self._r.get(_PREFIX + sid)
        if raw is None:
            return None
        s = Session(**json.loads(raw))
        now = time.time()
        if now - s.created_at > self._absolute or now - s.last_seen > self._idle:
            await self.delete(sid)
            return None
        if touch:
            s.last_seen = now
            await self.save(sid, s)
        return s

    async def save(self, sid: str, session: Session) -> None:
        remaining_abs = self._absolute - (time.time() - session.created_at)
        ttl = max(1, int(min(self._idle, remaining_abs)))
        await self._r.set(_PREFIX + sid, json.dumps(asdict(session)), ex=ttl)

    async def delete(self, sid: str) -> None:
        await self._r.delete(_PREFIX + sid)

    async def try_refresh_lock(self, sid: str, ttl_ms: int = 10_000) -> bool:
        """Cross-process lock so only one request refreshes a session's tokens at a time."""
        return bool(await self._r.set(f"{_PREFIX}refresh:{sid}", "1", nx=True, px=ttl_ms))

    async def release_refresh_lock(self, sid: str) -> None:
        await self._r.delete(f"{_PREFIX}refresh:{sid}")
