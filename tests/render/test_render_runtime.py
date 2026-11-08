"""Render glue: the entrypoint's URL building and the idempotent database bootstrap."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from urllib.parse import quote

import asyncpg
import pytest
from testcontainers.postgres import PostgresContainer

ROOT = Path(__file__).resolve().parents[2]
PG_IMAGE = "pgvector/pgvector:pg16"


def _load(name: str) -> ModuleType:
    path = ROOT / "infra/render" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"render_{name}", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


entrypoint = _load("entrypoint")
bootstrap_db = _load("bootstrap_db")


def test_database_urls_are_built_per_role_with_the_password_encoded() -> None:
    env = {
        "ADMIN_DATABASE_URL": (
            "postgresql://owner:ownerpw@dpg-abc.oregon-postgres.render.com:5432/pbip"
        ),
        "PBIP_APP_PASSWORD": "a/b+c=d e",
        "PBIP_MIGRATOR_PASSWORD": "m1g",
    }
    urls = entrypoint.database_urls(env)
    host = "dpg-abc.oregon-postgres.render.com:5432/pbip"
    assert urls["DATABASE_URL"] == f"postgresql+asyncpg://pbip_app:a%2Fb%2Bc%3Dd%20e@{host}"
    assert urls["MIGRATION_DATABASE_URL"] == f"postgresql+asyncpg://pbip_migrator:m1g@{host}"
    # The owner's own credentials never leak into the runtime URLs.
    assert "ownerpw" not in "".join(urls.values())


def test_no_admin_url_means_no_database_urls() -> None:
    assert entrypoint.database_urls({"PBIP_APP_PASSWORD": "x"}) == {}


def test_templates_expand_from_the_environment() -> None:
    env = {
        "PAYMENTS_CORE_HOSTPORT": "aurora-core:10000",
        "PAYMENTS_CORE_URL_TEMPLATE": "http://{PAYMENTS_CORE_HOSTPORT}",
        "MOCK_NETWORK_URL_TEMPLATE": "http://{PAYMENTS_CORE_HOSTPORT}/mock-network/v1",
        "PBIP_AUTH_URL": "https://auth.example.onrender.com",
        "OIDC_ISSUER_TEMPLATE": "{PBIP_AUTH_URL}/realms/aurora",
    }
    out = entrypoint.build_env(env)
    assert out["PAYMENTS_CORE_URL"] == "http://aurora-core:10000"
    assert out["MOCK_NETWORK_URL"] == "http://aurora-core:10000/mock-network/v1"
    assert out["OIDC_ISSUER"] == "https://auth.example.onrender.com/realms/aurora"
    assert out["PAYMENTS_CORE_HOSTPORT"] == "aurora-core:10000"  # originals are kept


def test_a_template_with_a_missing_variable_fails_loudly() -> None:
    with pytest.raises(SystemExit, match="NOPE"):
        entrypoint.expand_templates({"X_TEMPLATE": "http://{NOPE}"})


@pytest.fixture(scope="module")
def admin_url() -> Iterator[str]:
    with PostgresContainer(
        PG_IMAGE, username="owner", password="owner-pw", dbname="pbip", driver=None
    ) as pg:
        host, port = pg.get_container_host_ip(), int(pg.get_exposed_port(5432))
        yield f"postgresql://owner:owner-pw@{host}:{port}/pbip"


PASSWORDS = {"pbip_migrator": "mig/pw+1", "pbip_app": "app'pw\"2", "keycloak": "kc pw=3"}


def login_url(admin_url: str, user: str, password: str) -> str:
    host_port = admin_url.split("@")[1]
    return f"postgresql://{user}:{quote(password, safe='')}@{host_port}"


async def _connect(admin_url: str, user: str, password: str) -> asyncpg.Connection:
    return await asyncpg.connect(login_url(admin_url, user, password))


def test_bootstrap_creates_roles_schemas_and_is_repeatable(admin_url: str) -> None:
    first = asyncio.run(bootstrap_db.bootstrap(admin_url, PASSWORDS))
    again = asyncio.run(bootstrap_db.bootstrap(admin_url, PASSWORDS))  # idempotent
    assert first == again
    assert {"role pbip_app", "extension vector", "schema payments", "schema keycloak"} <= set(first)

    async def check() -> None:
        # The runtime role logs in with its awkward password and can use, not alter, the schemas.
        app = await _connect(admin_url, "pbip_app", PASSWORDS["pbip_app"])
        try:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await app.execute("CREATE TABLE payments.nope (id int)")
        finally:
            await app.close()
        # Tables the migrator creates are usable by the app role through default privileges.
        mig = await _connect(admin_url, "pbip_migrator", PASSWORDS["pbip_migrator"])
        try:
            await mig.execute("CREATE TABLE IF NOT EXISTS payments.t (id int)")
        finally:
            await mig.close()
        app = await _connect(admin_url, "pbip_app", PASSWORDS["pbip_app"])
        try:
            await app.execute("INSERT INTO payments.t VALUES (1)")
            assert await app.fetchval("SELECT count(*) FROM payments.t") == 1
        finally:
            await app.close()

    asyncio.run(check())


def test_password_rotation_takes_effect(admin_url: str) -> None:
    asyncio.run(bootstrap_db.bootstrap(admin_url, {**PASSWORDS, "pbip_app": "rotated-pw"}))

    async def login() -> int:
        conn = await _connect(admin_url, "pbip_app", "rotated-pw")
        try:
            return int(await conn.fetchval("SELECT 1"))
        finally:
            await conn.close()

    assert asyncio.run(login()) == 1


def test_placeholders_are_detected_so_a_half_configured_deploy_stops() -> None:
    env = {"PBIP_APP_URL": "https://REPLACE-ME-app.vercel.app", "PBIP_AUTH_URL": "https://ok.test"}
    assert entrypoint.placeholders(env) == ["PBIP_APP_URL"]
    assert entrypoint.placeholders({"PBIP_APP_URL": "https://aurora.vercel.app"}) == []
