"""Clickstream whitelist (UC11-AC2): PII never survives cleaning."""

from __future__ import annotations

import json
import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from intelligence.domain.collect import clean_event, truncate_ip

PII = [
    "Asha Verma",
    "asha.verma@example.com",
    "9453197648",
    "+91 94531 97648",
    "50100012345678",
    "ACCT-50100012345678",
    "my password is hunter2",
    "Flat 4B, MG Road, Pune",
]
PII_PATTERNS = [re.compile(r"\d{6,}"), re.compile(r"@"), re.compile(r"Verma|MG Road|hunter2")]


def _leaks(obj: object) -> bool:
    text = json.dumps(obj, default=str)
    return any(p.search(text) for p in PII_PATTERNS)


def base() -> dict[str, object]:
    return {"event_name": "click", "session_id": "s-abc", "page": "/app/payees"}


@pytest.mark.ac("UC11-AC2")
@pytest.mark.parametrize("value", PII)
@pytest.mark.parametrize(
    "field",
    [
        "element_id",
        "product_id",
        "recommendation_id",
        "page",
        "session_id",
        "prop:referrer_page",
        "prop:variant",
        "prop:name",
        "prop:input",
        "extra:email",
        "extra:name",
    ],
)
def test_known_pii_never_survives(field: str, value: str) -> None:
    e = base()
    kind, _, key = field.partition(":")
    if kind == "prop":
        e["properties"] = {key: value}
    elif kind == "extra":
        e[key] = value
    else:
        e[field] = value
    out = clean_event(e)
    assert out is None or not _leaks(out)


VALUES = st.one_of(
    st.text(max_size=40),
    st.sampled_from(PII),
    st.integers(),
    st.dictionaries(
        st.text(max_size=12),
        st.one_of(st.text(max_size=30), st.sampled_from(PII), st.integers(-(10**9), 10**9)),
        max_size=4,
    ),
)


@pytest.mark.ac("UC11-AC2")
@settings(max_examples=400)
@given(
    st.dictionaries(
        st.sampled_from(
            [
                "event_name",
                "session_id",
                "page",
                "element_id",
                "product_id",
                "recommendation_id",
                "properties",
                "device_type",
                "name",
                "email",
                "account_number",
                "text",
            ]
        ),
        VALUES,
    )
)
def test_fuzzed_events_store_only_whitelisted_safe_values(e: dict[str, object]) -> None:
    e.setdefault("event_name", "click")
    e.setdefault("session_id", "s1")
    out = clean_event(e)
    if out is None:
        return
    assert set(out) <= {
        "event_name",
        "page",
        "session_id",
        "element_id",
        "product_id",
        "recommendation_id",
        "properties",
        "device_type",
    }
    assert not _leaks(out)


def test_ip_truncation() -> None:
    assert truncate_ip("203.0.113.77") == "203.0.113.0"
    assert truncate_ip("2001:db8:abcd:12:1:2:3:4") == "2001:db8:abcd::"
    assert truncate_ip("garbage") is None
    assert truncate_ip(None) is None
