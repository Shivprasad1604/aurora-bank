"""Reuse the BFF test harness (fake Keycloak + fakeredis + real app) for security suites."""

import importlib.util
import sys
from pathlib import Path

_path = Path(__file__).resolve().parents[2] / "services" / "bff" / "tests" / "conftest.py"
_spec = importlib.util.spec_from_file_location("bff_test_harness", _path)
assert _spec and _spec.loader
_mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _mod  # dataclasses resolve their module via sys.modules
_spec.loader.exec_module(_mod)

harness = _mod.harness
Harness = _mod.Harness
echo = _mod.echo
