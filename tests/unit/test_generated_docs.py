"""Docs generated from code stay current (state machines)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_state_machine_diagrams_are_current() -> None:
    spec = importlib.util.spec_from_file_location(
        "state_diagrams", ROOT / "tools/state_diagrams.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert (ROOT / "docs/architecture/state-machines.md").read_text("utf-8") == mod.render(), (
        "state-machines.md is stale: run `uv run python tools/state_diagrams.py`"
    )
