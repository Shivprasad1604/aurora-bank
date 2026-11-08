"""Contracts first for events: every event type the code emits has a JSON-schema contract, and
the published event catalogue matches the contracts."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Literal event types passed to the outbox/emit helpers, e.g.
#   tx.events.emit(Streams.CASES, "CaseClosed", {...})
#   self._outbox.add(s, STREAM, "RiskAssessed", ...)
EMIT = re.compile(
    r"(?:\.emit|\.add|add_event)\(\s*(?:[\w.]+,\s*)?(?:[\w.]+,\s*)\"([A-Z][A-Za-z]+)\"", re.S
)
# Case-timeline event names (case_events rows), not stream events.
NOT_STREAM_EVENTS = {"ACTION_EXECUTED", "ACTION_REQUESTED", "CLOSED", "CLOSE_REQUESTED"}


def _catalogue():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "event_catalogue", ROOT / "tools/event_catalogue.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def emitted() -> set[str]:
    found: set[str] = set()
    for p in (ROOT / "services").rglob("*.py"):
        if "tests" in p.parts:
            continue
        found |= set(EMIT.findall(p.read_text("utf-8")))
    return found - NOT_STREAM_EVENTS


def test_scanner_finds_known_events() -> None:
    # Guards the regex itself: these are emitted through each style of helper.
    assert {
        "TransferStatusChanged",
        "CaseClosed",
        "RiskAssessed",
        "SendExternalPayment",
    } <= emitted()


def test_every_emitted_event_has_a_contract() -> None:
    missing = sorted(emitted() - set(_catalogue().events()))
    assert not missing, f"emitted without a contract in contracts/events: {missing}"


def test_event_catalogue_is_current() -> None:
    mod = _catalogue()
    assert (ROOT / "docs/architecture/event-catalogue.md").read_text("utf-8") == mod.render(), (
        "event-catalogue.md is stale: run `uv run python tools/event_catalogue.py`"
    )
