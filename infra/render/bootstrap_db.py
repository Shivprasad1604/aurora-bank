"""Idempotent database bootstrap for Render Postgres (the equivalent of infra/postgres/init).

Render gives one database and one owner role. PBIP needs three more roles and the schemas:

* `pbip_migrator` owns the schemas and runs Alembic (DDL).
* `pbip_app` is the runtime role: DML only, and the migrations revoke UPDATE/DELETE on the ledger
  and audit tables from it (journals and audit events are insert-only at the database).
* `keycloak` owns the `keycloak` schema Keycloak uses (it shares this database on Render).

Run as the pre-deploy command of the backend services (`python infra/render/bootstrap_db.py`);
safe to run repeatedly and concurrently (a Postgres advisory lock serialises it). It re-applies the
passwords on every run so rotating a secret and redeploying takes effect.

Environment: ADMIN_DATABASE_URL (the Render owner connection string), PBIP_APP_PASSWORD,
PBIP_MIGRATOR_PASSWORD, KEYCLOAK_DB_PASSWORD.
"""

from __future__ import annotations

import asyncio
import os
import sys

import asyncpg

SCHEMAS = ("payments", "fraud_ops", "audit", "network", "risk", "intel", "assistant")
ROLES = (
    ("pbip_migrator", "PBIP_MIGRATOR_PASSWORD"),
    ("pbip_app", "PBIP_APP_PASSWORD"),
    ("keycloak", "KEYCLOAK_DB_PASSWORD"),
)
LOCK_KEY = 7_262_024_001  # arbitrary, shared by every bootstrap run


def ident(name: str) -> str:
    """Quote an identifier (names here are constants, but never build SQL from raw text)."""
    return '"' + name.replace('"', '""') + '"'


async def ensure_role(conn: asyncpg.Connection, role: str, password: str) -> None:
    exists = await conn.fetchval("SELECT 1 FROM pg_roles WHERE rolname = $1", role)
    # CREATE/ALTER ROLE cannot take bind parameters, so let the server quote the name and the
    # password (format %I / %L) and run the statement it returns.
    template = "ALTER ROLE %I LOGIN PASSWORD %L" if exists else "CREATE ROLE %I LOGIN PASSWORD %L"
    statement = await conn.fetchval(
        "SELECT format($1::text, $2::text, $3::text)", template, role, password
    )
    await conn.execute(statement)


async def bootstrap(admin_url: str, passwords: dict[str, str]) -> list[str]:
    conn = await asyncpg.connect(admin_url)
    done: list[str] = []
    try:
        await conn.execute("SELECT pg_advisory_lock($1)", LOCK_KEY)
        database = await conn.fetchval("SELECT current_database()")
        for role, _ in ROLES:
            await ensure_role(conn, role, passwords[role])
            done.append(f"role {role}")
        # The owner must be able to hand out ownership and privileges (it is a member of them).
        for role in ("pbip_migrator", "keycloak"):
            await conn.execute(f"GRANT {ident(role)} TO CURRENT_USER")
        for extension in ("vector", "pgcrypto"):
            await conn.execute(f"CREATE EXTENSION IF NOT EXISTS {ident(extension)}")
            done.append(f"extension {extension}")
        await conn.execute(
            f"GRANT CONNECT ON DATABASE {ident(database)} TO pbip_app, pbip_migrator, keycloak"
        )
        await conn.execute(f"GRANT CREATE ON DATABASE {ident(database)} TO pbip_migrator, keycloak")
        for schema in SCHEMAS:
            await conn.execute(
                f"CREATE SCHEMA IF NOT EXISTS {ident(schema)} AUTHORIZATION pbip_migrator"
            )
            await conn.execute(f"GRANT USAGE ON SCHEMA {ident(schema)} TO pbip_app")
            await conn.execute(
                f"ALTER DEFAULT PRIVILEGES FOR ROLE pbip_migrator IN SCHEMA {ident(schema)} "
                "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO pbip_app"
            )
            await conn.execute(
                f"ALTER DEFAULT PRIVILEGES FOR ROLE pbip_migrator IN SCHEMA {ident(schema)} "
                "GRANT USAGE, SELECT ON SEQUENCES TO pbip_app"
            )
            done.append(f"schema {schema}")
        await conn.execute("CREATE SCHEMA IF NOT EXISTS keycloak AUTHORIZATION keycloak")
        done.append("schema keycloak")
        return done
    finally:
        await conn.execute("SELECT pg_advisory_unlock($1)", LOCK_KEY)
        await conn.close()


def main() -> None:
    admin = os.environ.get("ADMIN_DATABASE_URL")
    if not admin:
        raise SystemExit("ADMIN_DATABASE_URL is not set")
    passwords = {}
    for role, var in ROLES:
        value = os.environ.get(var)
        if not value:
            raise SystemExit(f"{var} is not set")
        passwords[role] = value
    done = asyncio.run(bootstrap(admin, passwords))
    sys.stdout.write("bootstrap ok: " + ", ".join(done) + "\n")


if __name__ == "__main__":
    main()
