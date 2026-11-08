"""The published authorization matrix matches the BFF allow-list it documents."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_authz_matrix_is_current() -> None:
    spec = importlib.util.spec_from_file_location("authz_matrix", ROOT / "tools/authz_matrix.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert (ROOT / "docs/security/authz-matrix.md").read_text("utf-8") == mod.render(), (
        "docs/security/authz-matrix.md is stale: run `uv run python tools/authz_matrix.py`"
    )


def test_staff_routes_never_include_customers_and_vice_versa() -> None:
    from bff.routes import ROUTES

    for r in ROUTES:
        if r.pattern.startswith("/ops/"):
            assert "CUSTOMER" not in r.roles, r.pattern
        elif "CUSTOMER" in r.roles:
            assert r.roles == ("CUSTOMER",), f"{r.pattern} mixes customer and staff roles"
