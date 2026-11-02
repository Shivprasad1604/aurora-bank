"""Injectable clock. Code never calls `datetime.now()` directly so tests can control time."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import Protocol

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


class Clock(Protocol):
    def now(self) -> datetime:
        """Current time, timezone-aware UTC."""
        ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class FixedClock:
    """A controllable clock for tests (SLA breaches, OTP expiry, cooling periods)."""

    def __init__(self, at: datetime) -> None:
        if at.tzinfo is None:
            raise ValueError("FixedClock requires a timezone-aware datetime")
        self._now = at.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta

    def set(self, at: datetime) -> None:
        self._now = at.astimezone(UTC)


def to_ist(dt: datetime) -> datetime:
    """Convert an aware datetime to IST for display."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime")
    return dt.astimezone(IST)


def format_display_date(dt: datetime) -> str:
    """`DD MMM YYYY` in IST, e.g. `03 Nov 2026`."""
    return to_ist(dt).strftime("%d %b %Y")
