"""Contracts first: every route a service exposes is documented in its OpenAPI contract.

The web client is generated from `contracts/openapi/*.yaml`, so an undocumented route would be
unreachable from typed code (or tempt hand-written calls). Operation ids must match exactly.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
SERVICES = {
    "payments_core": ("payments-core.yaml", "mock-network.yaml"),
    "risk_engine": ("risk-engine.yaml",),
    "intelligence": ("intelligence.yaml",),
}
METHODS = {"get", "post", "put", "patch", "delete"}
IGNORED = {"liveness", "readiness", "metrics"}
# Hidden from the schema on purpose (dev-only OTP inbox, 404 outside ENV=dev).
HIDDEN = {"devOtpInbox"}


def _ops(spec: dict[str, Any]) -> dict[str, str]:
    out = {}
    for path, item in spec.get("paths", {}).items():
        for method, op in item.items():
            if method in METHODS and isinstance(op, dict) and op.get("operationId"):
                out[op["operationId"]] = f"{method.upper()} {path}"
    return out


def _documented(contracts: tuple[str, ...]) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in contracts:
        out |= _ops(yaml.safe_load((ROOT / "contracts/openapi" / c).read_text("utf-8")))
    return out


def _app_ops(service: str) -> dict[str, str]:
    module = importlib.import_module(f"{service}.main")
    return {k: v for k, v in _ops(module.build_app().openapi()).items() if k not in IGNORED}


@pytest.mark.parametrize(("service", "contract"), sorted(SERVICES.items()))
def test_every_route_is_in_the_contract(service: str, contract: tuple[str, ...]) -> None:
    documented = _documented(contract)
    implemented = _app_ops(service)
    missing = {k: v for k, v in implemented.items() if k not in documented}
    assert not missing, f"undocumented in {contract}: {missing}"


@pytest.mark.parametrize(("service", "contract"), sorted(SERVICES.items()))
def test_contract_paths_match_implementation(service: str, contract: tuple[str, ...]) -> None:
    documented = _documented(contract)
    implemented = _app_ops(service)
    wrong = {
        k: (documented[k], v)
        for k, v in implemented.items()
        if k in documented and documented[k] != v
    }
    assert not wrong, f"method/path differs (contract, implementation): {wrong}"


@pytest.mark.parametrize(("service", "contract"), sorted(SERVICES.items()))
def test_contract_documents_no_missing_routes(service: str, contract: tuple[str, ...]) -> None:
    """Stale contract entries would generate client calls that 404."""
    stale = {
        k: v
        for k, v in _documented(contract).items()
        if k not in _app_ops(service) and k not in HIDDEN
    }
    assert not stale, f"documented but not implemented: {stale}"


def _deref(spec: dict[str, Any], node: Any) -> Any:
    """Follow local and cross-file (`./common.yaml#/...`) refs within contracts/openapi."""
    while isinstance(node, dict) and "$ref" in node:
        file, _, pointer = node["$ref"].partition("#")
        if file:
            spec = yaml.safe_load((ROOT / "contracts/openapi" / file).read_text("utf-8"))
        node = spec
        for part in pointer.strip("/").split("/"):
            node = node[part]
    return node


def _body_enums(spec: dict[str, Any]) -> dict[tuple[str, str], frozenset[str]]:
    """(operationId, property) → enum values of each top-level request-body property."""
    out: dict[tuple[str, str], frozenset[str]] = {}
    for item in spec.get("paths", {}).values():
        for method, op in item.items():
            if method not in METHODS or not isinstance(op, dict) or "requestBody" not in op:
                continue
            content = _deref(spec, op["requestBody"]).get("content", {})
            schema = _deref(spec, content.get("application/json", {}).get("schema", {}))
            for name, prop in (schema.get("properties") or {}).items():
                values = _deref(spec, prop).get("enum")
                if values:
                    out[(op["operationId"], name)] = frozenset(map(str, values))
    return out


@pytest.mark.parametrize(("service", "contract"), sorted(SERVICES.items()))
def test_request_enums_match_implementation(service: str, contract: tuple[str, ...]) -> None:
    """A contract enum the service rejects makes the generated client send 422s."""
    documented: dict[tuple[str, str], frozenset[str]] = {}
    for c in contract:
        spec = yaml.safe_load((ROOT / "contracts/openapi" / c).read_text("utf-8"))
        documented |= _body_enums(spec)
    module = importlib.import_module(f"{service}.main")
    implemented = _body_enums(module.build_app().openapi())
    wrong = {
        k: (sorted(documented[k]), sorted(v))
        for k, v in implemented.items()
        if k in documented and documented[k] != v
    }
    assert not wrong, f"enum differs (contract, implementation): {wrong}"
