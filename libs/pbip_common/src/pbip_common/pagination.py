"""Opaque cursor pagination: `{items, next_cursor}`."""

from __future__ import annotations

import base64
import json
from typing import Any

from pydantic import BaseModel

from pbip_common.errors import ValidationFailed


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None = None


def encode_cursor(values: dict[str, Any]) -> str:
    raw = json.dumps(values, separators=(",", ":"), sort_keys=True, default=str).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if not cursor:
        return None
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValidationFailed("invalid cursor") from exc
    if not isinstance(value, dict):
        raise ValidationFailed("invalid cursor")
    return value
