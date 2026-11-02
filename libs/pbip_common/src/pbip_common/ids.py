"""UUIDv7 identifiers (RFC 9562): time-ordered, so B-tree inserts stay append-mostly."""

from __future__ import annotations

import secrets
import threading
import time
import uuid

_lock = threading.Lock()
_last_ms = 0
_seq = 0


def uuid7(now_ms: int | None = None) -> uuid.UUID:
    """Return a new UUIDv7, monotonic within this process.

    A 12-bit counter in `rand_a` keeps ids generated in the same millisecond ordered.
    """
    global _last_ms, _seq
    with _lock:
        ms = now_ms if now_ms is not None else time.time_ns() // 1_000_000
        if ms <= _last_ms:
            ms = _last_ms
            _seq += 1
            if _seq > 0xFFF:  # counter overflow: borrow the next millisecond
                ms += 1
                _seq = 0
        else:
            _seq = secrets.randbits(8)  # random start leaves headroom for the counter
        _last_ms = ms
        seq = _seq
    rand_b = secrets.randbits(62)
    value = (ms & 0xFFFF_FFFF_FFFF) << 80
    value |= 0x7 << 76
    value |= seq << 64
    value |= 0b10 << 62
    value |= rand_b
    return uuid.UUID(int=value)


def uuid7_ms(u: uuid.UUID) -> int:
    """Extract the Unix-millisecond timestamp from a UUIDv7."""
    return u.int >> 80


def new_id() -> uuid.UUID:
    """Default primary-key factory."""
    return uuid7()
