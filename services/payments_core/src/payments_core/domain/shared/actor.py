"""Who performed an action, for audit and authorization."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ActorInfo:
    actor_type: str
    actor_id: str | None
    ip: str | None = None
    user_agent: str | None = None
    device_id: str | None = None

    @classmethod
    def system(cls, name: str = "system") -> ActorInfo:
        return cls("SYSTEM", name)
