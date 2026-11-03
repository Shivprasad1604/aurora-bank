"""Clickstream collection rules (SPEC 14, UC-11): allow-list, size limits, IP truncation.

Only named events with allow-listed property keys are kept, and property values are restricted
to short identifiers / numbers — never free text — so names, account numbers, emails, phones
or typed input cannot reach storage (UC11-AC2).
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any

MAX_EVENTS = 50
MAX_BYTES = 32 * 1024
EVENT_NAMES = {
    "page_view",
    "click",
    "session_start",
    "session_end",
    "product_view",
    "product_dwell",
    "reco_impression",
    "reco_click",
    "reco_dismiss",
    "assistant_open",
    "assistant_message",
}
PROPERTY_KEYS = {
    "duration_ms",
    "position",
    "dwell_ms",
    "referrer_page",
    "step",
    "variant",
    "result",
    "tab",
}
SAFE_VALUE = re.compile(r"^[A-Za-z0-9_\-/.]{1,64}$")
PAGE = re.compile(r"^/(app|ops)(/[A-Za-z0-9_\-]{1,40}){0,4}$")
ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
DIGITS_RUN = re.compile(r"\d{6,}")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def truncate_ip(ip: str | None) -> str | None:
    if not ip:
        return None
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    prefix = 24 if addr.version == 4 else 48
    return str(ipaddress.ip_network(f"{addr}/{prefix}", strict=False).network_address)


def _safe_str(v: Any) -> bool:
    return (
        isinstance(v, str)
        and bool(SAFE_VALUE.match(v))
        and not DIGITS_RUN.search(v)
        and "@" not in v
    )


def clean_event(e: dict[str, Any]) -> dict[str, Any] | None:
    """Return a whitelisted copy of the event, or None to drop it."""
    name = e.get("event_name")
    if not isinstance(name, str) or name not in EVENT_NAMES:
        return None
    page = e.get("page")
    if page is not None and not (isinstance(page, str) and PAGE.match(page)):
        return None
    out: dict[str, Any] = {"event_name": e["event_name"], "page": page}
    session = e.get("session_id")
    if not isinstance(session, str) or not (
        UUID_RE.match(session) or (ID.match(session) and not DIGITS_RUN.search(session))
    ):
        return None  # SDK ids are random UUIDs; a long digit run could be a phone number
    out["session_id"] = session  # random client token
    for key in ("element_id", "product_id", "recommendation_id"):
        v = e.get(key)
        if v is None:
            continue
        if key == "recommendation_id" and isinstance(v, str) and UUID_RE.match(v):
            out[key] = v
            continue
        # Identifiers only — a long digit run could be an account or phone number.
        if not (isinstance(v, str) and ID.match(v) and not DIGITS_RUN.search(v.replace("-", ""))):
            return None
        out[key] = v
    props: dict[str, Any] = {}
    raw_props = e.get("properties")
    for k, v in (raw_props if isinstance(raw_props, dict) else {}).items():
        if k not in PROPERTY_KEYS:
            continue  # unknown keys are dropped, never stored
        if isinstance(v, bool) or (isinstance(v, int | float) and abs(v) < 10**6) or _safe_str(v):
            props[k] = v
    out["properties"] = props
    device = e.get("device_type")
    out["device_type"] = device if device in ("mobile", "desktop", "tablet") else None
    return out
