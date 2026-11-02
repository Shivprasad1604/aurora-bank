"""Redis token-bucket rate limiter (atomic via Lua)."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from pbip_common.errors import RateLimited

_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_per_s = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1]) or capacity
local ts = tonumber(data[2]) or now
tokens = math.min(capacity, tokens + (now - ts) * refill_per_s)
local allowed = 0
if tokens >= 1 then
  tokens = tokens - 1
  allowed = 1
end
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, math.ceil(capacity / refill_per_s) + 1)
return allowed
"""


@dataclass(frozen=True, slots=True)
class Limit:
    name: str
    capacity: int
    per_seconds: int

    @property
    def refill_per_s(self) -> float:
        return self.capacity / self.per_seconds


class RateLimiter:
    def __init__(self, redis: Any) -> None:
        self._r = redis
        self._script = redis.register_script(_LUA)

    async def hit(self, limit: Limit, subject: str) -> None:
        allowed = await self._script(
            keys=[f"bff:rl:{limit.name}:{subject}"],
            args=[limit.capacity, limit.refill_per_s, time.time()],
        )
        if int(allowed) != 1:
            raise RateLimited(f"rate limit exceeded: {limit.name}")


# SPEC 18 rate limits.
TRANSFER_CREATE = Limit("transfer_create", 10, 60)
TRANSFER_CONFIRM = Limit("transfer_confirm", 10, 60)
PAYEE_ADD = Limit("payee_add", 5, 3600)
NAME_CHECK = Limit("name_check", 20, 3600)
COLLECT = Limit("collect", 60, 60)
ASSISTANT_MINUTE = Limit("assistant_minute", 20, 60)
ASSISTANT_DAY = Limit("assistant_day", 100, 86400)
STAFF_REVEAL = Limit("staff_reveal", 30, 3600)
DEFAULT = Limit("default", 300, 60)
LOGIN = Limit("login", 20, 60)
