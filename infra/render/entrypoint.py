"""Container entrypoint on Render: build connection URLs, then exec the service command.

render.yaml can hand a service pieces (the database owner's connection string, another service's
`host:port`, generated secrets) but cannot join them. This script does the joining at container
start so the services need no Render-specific code:

* `ADMIN_DATABASE_URL` (the Render Postgres owner) + `PBIP_APP_PASSWORD` / `PBIP_MIGRATOR_PASSWORD`
  -> `DATABASE_URL` (runtime role `pbip_app`, asyncpg driver) and `MIGRATION_DATABASE_URL`
  (`pbip_migrator`). Passwords are percent-encoded: generated values can contain `/`, `+`, `=`.
* any variable named `X_TEMPLATE` -> variable `X`, with `{NAME}` placeholders replaced from the
  environment (for example `PAYMENTS_CORE_URL_TEMPLATE=http://{PAYMENTS_CORE_HOSTPORT}`).

Usage (Dockerfile ENTRYPOINT): `python /app/infra/render/entrypoint.py <command> [args...]`
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from urllib.parse import quote, urlsplit

PLACEHOLDER = re.compile(r"\{([A-Z][A-Z0-9_]*)\}")


def database_urls(env: Mapping[str, str]) -> dict[str, str]:
    """Role-specific URLs derived from the Render owner connection string."""
    admin = env.get("ADMIN_DATABASE_URL")
    if not admin:
        return {}
    parts = urlsplit(admin)
    if not parts.hostname:
        raise SystemExit("ADMIN_DATABASE_URL has no host")
    host, port, database = parts.hostname, parts.port or 5432, parts.path.lstrip("/")
    out: dict[str, str] = {}
    for var, user, password_var in (
        ("DATABASE_URL", "pbip_app", "PBIP_APP_PASSWORD"),
        ("MIGRATION_DATABASE_URL", "pbip_migrator", "PBIP_MIGRATOR_PASSWORD"),
    ):
        password = env.get(password_var)
        if password:
            out[var] = (
                f"postgresql+asyncpg://{user}:{quote(password, safe='')}@{host}:{port}/{database}"
            )
    return out


def expand_templates(env: Mapping[str, str]) -> dict[str, str]:
    """`X_TEMPLATE` -> `X`, substituting `{NAME}` from the environment (missing: an error)."""
    out: dict[str, str] = {}
    for key, template in env.items():
        if not key.endswith("_TEMPLATE") or key == "_TEMPLATE":
            continue

        def sub(m: re.Match[str], key: str = key) -> str:
            name = m.group(1)
            if name not in env:
                raise SystemExit(f"{key} refers to {{{name}}}, which is not set")
            return env[name]

        out[key.removesuffix("_TEMPLATE")] = PLACEHOLDER.sub(sub, template)
    return out


def placeholders(env: Mapping[str, str]) -> list[str]:
    """Variables still holding a REPLACE-ME placeholder from render.yaml's aurora-urls group."""
    return sorted(key for key, value in env.items() if "REPLACE-ME" in value)


def build_env(env: Mapping[str, str]) -> dict[str, str]:
    merged = dict(env)
    merged.update(database_urls(env))
    merged.update(expand_templates(merged))
    return merged


def main(argv: list[str]) -> None:
    if not argv:
        raise SystemExit("usage: entrypoint.py <command> [args...]")
    left = placeholders(os.environ)
    if left:
        sys.stderr.write(
            f"{', '.join(left)} still hold REPLACE-ME placeholders: edit the aurora-urls "
            "environment group in the Render dashboard, then redeploy.\n"
        )
        raise SystemExit(64)
    os.environ.update(build_env(os.environ))
    os.execvp(argv[0], argv)  # noqa: S606 - the command comes from the Dockerfile/render.yaml


if __name__ == "__main__":
    main(sys.argv[1:])
