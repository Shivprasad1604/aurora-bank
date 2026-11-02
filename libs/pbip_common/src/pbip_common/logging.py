"""structlog JSON logging with a PII-masking processor.

Masking runs on every event dict before rendering, so a developer who logs a request body
by mistake still does not leak account numbers, OTPs, contact data or tokens.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping, MutableMapping
from typing import Any

import structlog

SENSITIVE_KEYS = frozenset(
    {
        "account_number",
        "account_no",
        "otp",
        "code",
        "email",
        "phone",
        "mobile",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "authorization",
        "password",
        "secret",
        "cookie",
        "set-cookie",
        "pan",
        "aadhaar",
        "card_number",
    }
)
MASK = "***"

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_LONG_DIGITS = re.compile(r"\b\d{9,18}\b")  # account / card / phone-like digit runs
_PHONE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
_BEARER = re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+")


def mask_text(text: str) -> str:
    """Mask PII-like patterns inside free text."""
    text = _BEARER.sub("Bearer ***", text)
    text = _EMAIL.sub("***@***", text)
    text = _PHONE.sub("***PHONE***", text)
    return _LONG_DIGITS.sub(lambda m: "***" + m.group(0)[-4:], text)


def _mask_value(key: str, value: Any) -> Any:
    if key.lower() in SENSITIVE_KEYS:
        return MASK
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, Mapping):
        return {k: _mask_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_mask_value(key, v) for v in value]
    return value


def mask_pii(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    """structlog processor: mask sensitive keys and PII-like values."""
    for key in list(event_dict.keys()):
        if key in ("timestamp", "level", "logger", "trace_id", "request_id"):
            continue
        event_dict[key] = _mask_value(key, event_dict[key])
    return event_dict


def configure_logging(service: str, version: str, level: str = "INFO") -> None:
    """Configure structlog for JSON output to stdout."""
    logging.basicConfig(format="%(message)s", stream=sys.stdout, level=level.upper())
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            mask_pii,
            structlog.processors.EventRenamer("event"),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level.upper())),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )
    structlog.contextvars.bind_contextvars(service=service, version=version)
    # Per-request client logs would flood the output and can include URLs with identifiers.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
