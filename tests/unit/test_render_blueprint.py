"""render.yaml: wiring, plans, secrets and cost, checked without deploying anything (ADR 0020)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT = yaml.safe_load((ROOT / "infra/render/render.yaml").read_text("utf-8"))
SERVICES: list[dict[str, Any]] = BLUEPRINT["services"]
BY_NAME = {s["name"]: s for s in SERVICES}
GROUPS = {g["name"]: g for g in BLUEPRINT["envVarGroups"]}

# Monthly USD from https://render.com/pricing.md (fetched 2026-11-08).
COMPUTE = {"0.5c-512mb": 7, "1c-2g": 25}
KEY_VALUE = {"256mb": 10, "1g": 20}
POSTGRES = {"0.5c-1g": 19, "1c-2g": 40}
SECRET_WORDS = ("PASSWORD", "SECRET", "KEY", "PEPPER", "AUTH")


def monthly_cost() -> int:
    total = 0
    for s in SERVICES:
        total += KEY_VALUE[s["plan"]] if s["type"] == "keyvalue" else COMPUTE[s["plan"]]
    return total + sum(POSTGRES[d["plan"]] for d in BLUEPRINT["databases"])


def env_entries(service: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in service.get("envVars", []) if "fromGroup" not in e]


def test_every_plan_is_a_known_priced_plan() -> None:
    for s in SERVICES:
        table = KEY_VALUE if s["type"] == "keyvalue" else COMPUTE
        assert s["plan"] in table, f"{s['name']}: unpriced plan {s['plan']}"
    for d in BLUEPRINT["databases"]:
        assert d["plan"] in POSTGRES


def test_services_reference_only_things_that_exist() -> None:
    databases = {d["name"] for d in BLUEPRINT["databases"]}
    for s in SERVICES:
        for e in s.get("envVars", []):
            if "fromGroup" in e:
                assert e["fromGroup"] in GROUPS, (s["name"], e["fromGroup"])
            if "fromService" in e:
                ref = e["fromService"]
                target = BY_NAME[ref["name"]]
                assert target["type"] == ref["type"], (s["name"], ref)
                # Workers have no internal address and cannot be referenced.
                assert target["type"] != "worker"
            if "fromDatabase" in e:
                assert e["fromDatabase"]["name"] in databases


def test_every_template_placeholder_is_defined_for_that_service() -> None:
    """A {NAME} in a *_TEMPLATE must be a variable the service really receives."""
    for s in SERVICES:
        names = {e["key"] for e in env_entries(s)}
        for group in (e["fromGroup"] for e in s.get("envVars", []) if "fromGroup" in e):
            names |= {e["key"] for e in GROUPS[group]["envVars"]}
        for e in env_entries(s):
            if e["key"].endswith("_TEMPLATE"):
                for name in re.findall(r"\{([A-Z0-9_]+)\}", e["value"]):
                    assert name in names, f"{s['name']}: {e['key']} uses undefined {{{name}}}"


def test_secrets_are_generated_or_prompted_never_written_in_the_file() -> None:
    entries = [(g, e) for g in GROUPS.values() for e in g["envVars"]] + [
        (s, e) for s in SERVICES for e in env_entries(s)
    ]
    for owner, e in entries:
        key = e["key"]
        if any(w in key for w in SECRET_WORDS) and not key.endswith(("_TEMPLATE", "_URL")):
            assert e.get("generateValue") or e.get("sync") is False or "fromService" in e, (
                owner["name"],
                e["key"],
            )
    # Groups cannot prompt (sync: false is not allowed there).
    for g in GROUPS.values():
        assert all("sync" not in e for e in g["envVars"]), g["name"]


def test_only_the_bff_keycloak_and_mailpit_are_public() -> None:
    assert {s["name"] for s in SERVICES if s["type"] == "web"} == {
        "aurora-bff",
        "aurora-keycloak",
        "aurora-mailpit",
    }
    for s in SERVICES:
        if s["type"] in ("web", "pserv", "worker"):
            assert (ROOT / s["dockerfilePath"]).is_file(), s["dockerfilePath"]
            assert s["runtime"] == "docker" and s["region"] == "singapore"
    assert BLUEPRINT["databases"][0]["ipAllowList"] == []  # no external access by default
    assert BY_NAME["aurora-kv"]["ipAllowList"] == []


def test_python_services_start_through_the_entrypoint_on_render_port_10000() -> None:
    for s in SERVICES:
        cmd = s.get("dockerCommand")
        if s["type"] in ("web", "pserv") and s["name"] not in ("aurora-keycloak", "aurora-mailpit"):
            assert "-b 0.0.0.0:10000" in cmd, s["name"]
        if cmd:
            assert cmd.startswith("python infra/render/entrypoint.py "), s["name"]
    for name in ("aurora-payments-core", "aurora-risk-engine", "aurora-intelligence"):
        pre = BY_NAME[name]["preDeployCommand"]
        # Each backend bootstraps the roles itself, so deploy order does not matter.
        assert "bootstrap_db.py" in pre and "alembic" in pre


def test_one_database_pool_budget_fits_render_postgres() -> None:
    """Render Postgres allows 100 connections: processes x (pool + overflow) + Keycloak."""
    common = {e["key"]: e["value"] for e in GROUPS["aurora-common"]["envVars"]}
    per_process = int(common["DB_POOL_SIZE"]) + int(common["DB_MAX_OVERFLOW"])
    db_processes = 0
    for name in (
        "aurora-payments-core",
        "aurora-risk-engine",
        "aurora-intelligence",
        "aurora-payments-worker",
        "aurora-risk-worker",
        "aurora-intel-worker",
    ):
        workers = re.search(r"-w (\d+)", BY_NAME[name].get("dockerCommand", ""))
        db_processes += int(workers.group(1)) if workers else 1
    keycloak_pool = 8  # KC_DB_POOL_MAX_SIZE default in keycloak-entrypoint.sh
    assert db_processes * per_process + keycloak_pool + 10 <= 100  # +10 for admin and pre-deploy


def test_the_deployment_guide_states_the_monthly_cost_this_blueprint_has() -> None:
    guide = (ROOT / "docs/ops/deployment.md").read_text("utf-8")
    assert f"${monthly_cost()}" in guide, (
        f"docs/ops/deployment.md must state the blueprint's ${monthly_cost()}/month "
        "(update it when plans change)"
    )


@pytest.mark.parametrize("name", ["aurora-bff", "aurora-keycloak"])
def test_health_checks_hit_endpoints_that_exist(name: str) -> None:
    path = BY_NAME[name]["healthCheckPath"]
    assert path in ("/health/ready", "/realms/aurora")
