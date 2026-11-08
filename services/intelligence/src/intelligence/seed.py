"""`pbip-intel-seed`: load generated data into the intel schema, then run the nightly job.

uv run pbip-intel-seed --data data/out --env-file infra/compose/.env [--reset]

Dev-only operator tool. `auth_sub` equals the generator's customer id, the same value
`pbip-seed` uses as the Keycloak user id (ADR 0009).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import asyncpg
import polars as pl
import yaml
from pbip_common.categories import default_categoriser
from pbip_common.crypto import hmac_hex
from pbip_common.ids import uuid7

from intelligence.bootstrap import build_container
from intelligence.domain.investing import QUESTIONS
from intelligence.settings import IntelSettings

INTEL_TABLES = (
    "recommendation_feedback",
    "recommendations",
    "loan_applications",
    "risk_profiles",
    "customer_products",
    "segments",
    "behaviour_profiles",
    "transfer_facts",
    "txn_facts",
    "clickstream_events",
    "consents",
    "customer_flags",
    "customer_attributes",
    "processed_events",
    "outbox",
)
PRODUCT_COLS = (
    "id",
    "family",
    "subtype",
    "name",
    "description",
    "risk_level",
    "rate_bps",
    "min_amount_minor",
    "max_amount_minor",
    "min_tenure_months",
    "max_tenure_months",
    "lock_in_months",
    "tax_benefit",
    "eligibility",
    "status",
)


def read_env(path: Path) -> dict[str, str]:
    env: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def _age(dob: str, today: date) -> int:
    d = date.fromisoformat(dob)
    return today.year - d.year - ((today.month, today.day) < (d.month, d.day))


def load_catalogue(path: Path) -> list[dict[str, Any]]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        {**p, "status": "ACTIVE", "eligibility": p.get("eligibility") or {}}
        for p in doc["products"]
    ]


async def load_products(conn: asyncpg.Connection, catalogue: Path) -> int:
    products = load_catalogue(catalogue)
    await conn.executemany(
        f"INSERT INTO intel.products ({', '.join(PRODUCT_COLS)}) VALUES "  # noqa: S608  # nosec B608 (identifiers from code, values bound)
        f"({', '.join(f'${i + 1}' for i in range(len(PRODUCT_COLS)))}) "
        "ON CONFLICT (id) DO UPDATE SET name = excluded.name, rate_bps = excluded.rate_bps, "
        "description = excluded.description, eligibility = excluded.eligibility, "
        "risk_level = excluded.risk_level, min_amount_minor = excluded.min_amount_minor, "
        "max_amount_minor = excluded.max_amount_minor",
        [
            tuple(json.dumps(p[c]) if c == "eligibility" else p[c] for c in PRODUCT_COLS)
            for p in products
        ],
    )
    return len(products)


async def load(
    dsn: str, data: Path, catalogue: Path, hmac_key: bytes, reset: bool
) -> dict[str, int]:
    def subject(cid: str) -> str:
        return hmac_hex(hmac_key, f"subject:{cid}")

    cat = default_categoriser()
    stats: dict[str, int] = {}
    conn = await asyncpg.connect(dsn)
    try:
        async with conn.transaction():
            if reset:
                for t in INTEL_TABLES:
                    await conn.execute(f"DELETE FROM intel.{t}")  # noqa: S608  # nosec B608 (identifiers from code, values bound)
            stats["products"] = await load_products(conn, catalogue)
            customers = pl.read_parquet(data / "customers.parquet")
            today = datetime.now(UTC).date()
            await conn.copy_records_to_table(
                "customer_attributes",
                schema_name="intel",
                columns=[
                    "customer_id",
                    "subject_id",
                    "auth_sub",
                    "age",
                    "age_band",
                    "income_band",
                    "employment_type",
                    "city_tier",
                    "updated_at",
                ],
                records=[
                    (
                        UUID(c["customer_id"]),
                        subject(c["customer_id"]),
                        c["customer_id"],
                        _age(c["dob"], today),
                        c["age_band"],
                        c["income_band"],
                        c["employment_type"],
                        int(c["city_tier"]),
                        datetime.now(UTC),
                    )
                    for c in customers.iter_rows(named=True)
                ],
            )
            joined = {c["customer_id"]: c["joined_at"] for c in customers.iter_rows(named=True)}
            consents = pl.read_parquet(data / "consents.parquet")
            await conn.copy_records_to_table(
                "consents",
                schema_name="intel",
                columns=[
                    "id",
                    "customer_id",
                    "purpose",
                    "granted",
                    "notice_version",
                    "granted_at",
                    "withdrawn_at",
                ],
                records=[
                    (
                        uuid7(),
                        UUID(r["customer_id"]),
                        r["purpose"],
                        r["granted"],
                        "2026-10",
                        joined[r["customer_id"]],
                        None,
                    )
                    for r in consents.iter_rows(named=True)
                ],
            )
            analytics_ok = {
                r["customer_id"]
                for r in consents.iter_rows(named=True)
                if r["purpose"] == "ANALYTICS" and r["granted"]
            }
            clicks = pl.read_parquet(data / "clickstream.parquet")
            rows = [
                (
                    UUID(r["event_id"]),
                    subject(r["customer_id"]),
                    r["session_id"][:64],
                    r["event_name"],
                    r["page"],
                    None,
                    r["product_id"],
                    None,
                    "{}",
                    r["device_type"],
                    None,
                    r["occurred_at"],
                    r["occurred_at"],
                )
                for r in clicks.iter_rows(named=True)
                if r["customer_id"] in analytics_ok
            ]
            await conn.copy_records_to_table(
                "clickstream_events",
                schema_name="intel",
                columns=[
                    "event_id",
                    "subject_id",
                    "session_id",
                    "event_name",
                    "page",
                    "element_id",
                    "product_id",
                    "recommendation_id",
                    "properties",
                    "device_type",
                    "truncated_ip",
                    "occurred_at",
                    "received_at",
                ],
                records=rows,
            )
            stats["clickstream"] = len(rows)
            txns = pl.read_parquet(data / "transactions.parquet")
            await conn.copy_records_to_table(
                "txn_facts",
                schema_name="intel",
                columns=[
                    "txn_id",
                    "customer_id",
                    "subject_id",
                    "account_id",
                    "direction",
                    "amount_minor",
                    "balance_after_minor",
                    "category",
                    "merchant",
                    "channel",
                    "occurred_at",
                ],
                records=[
                    (
                        UUID(r["txn_id"]),
                        UUID(r["customer_id"]),
                        subject(r["customer_id"]),
                        UUID(r["account_id"]),
                        r["direction"],
                        int(r["amount_minor"]),
                        r["balance_after_minor"],
                        cat.categorise(r["merchant_code"], r["channel"]),
                        r["merchant"],
                        r["channel"] or "OTHER",
                        r["occurred_at"],
                    )
                    for r in txns.iter_rows(named=True)
                ],
            )
            stats["txn_facts"] = txns.height
            transfers = pl.read_parquet(data / "transfers.parquet")
            await conn.copy_records_to_table(
                "transfer_facts",
                schema_name="intel",
                columns=["transfer_id", "customer_id", "initiated_at", "max_stage", "final_status"],
                records=[
                    (
                        UUID(r["transfer_id"]),
                        UUID(r["customer_id"]),
                        r["occurred_at"],
                        2 if r["status"] in ("COMPLETED", "REVERSED") else 1,
                        r["status"],
                    )
                    for r in transfers.iter_rows(named=True)
                ],
            )
            holdings = pl.read_parquet(data / "product_holdings.parquet")
            await conn.copy_records_to_table(
                "customer_products",
                schema_name="intel",
                columns=["customer_id", "product_id", "opened_at", "status"],
                records=[
                    (UUID(r["customer_id"]), r["product_code"], r["opened_at"], r["status"])
                    for r in holdings.iter_rows(named=True)
                ],
            )
            risk = pl.read_parquet(data / "risk_profiles.parquet")
            ids = [str(q["id"]) for q in QUESTIONS]
            await conn.copy_records_to_table(
                "risk_profiles",
                schema_name="intel",
                columns=[
                    "id",
                    "customer_id",
                    "answers",
                    "score",
                    "category",
                    "valid_until",
                    "created_at",
                ],
                records=[
                    (
                        uuid7(),
                        UUID(r["customer_id"]),
                        json.dumps(dict(zip(ids, (a - 1 for a in r["answers"]), strict=True))),
                        int(r["score"]),
                        r["category"],
                        r["created_at"].replace(year=r["created_at"].year + 1),
                        r["created_at"],
                    )
                    for r in risk.iter_rows(named=True)
                ],
            )
            stats["customers"] = customers.height
    finally:
        await conn.close()
    return stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pbip-intel-seed")
    ap.add_argument("--data", type=Path, default=Path("data/out"))
    ap.add_argument("--catalogue", type=Path, default=Path("data/products/catalogue.yaml"))
    ap.add_argument("--env-file", type=Path, default=Path("infra/compose/.env"))
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--skip-nightly", action="store_true")
    args = ap.parse_args(argv)
    env = read_env(args.env_file)
    port = env.get("POSTGRES_HOST_PORT", "5432")
    user, pw = (
        env.get("POSTGRES_USER", "pbip_admin"),
        env.get("POSTGRES_PASSWORD", "change-me-admin"),
    )
    creds = f"{user}:{pw}"
    db = env.get("POSTGRES_DB", "pbip")
    hmac_key = env.get("PBIP_HMAC_KEY", "dev-only-hmac-key-change-me-0123456789")
    # Hosted stack (Render): the owner's external connection string replaces the localhost default.
    plain_url = env.get("PBIP_ADMIN_DATABASE_URL") or f"postgresql://{creds}@localhost:{port}/{db}"
    async_url = plain_url.replace("postgresql://", "postgresql+asyncpg://", 1)
    stats = asyncio.run(
        load(
            plain_url,
            args.data,
            args.catalogue,
            hmac_key.encode(),
            args.reset,
        )
    )
    sys.stdout.write(f"loaded: {stats}\n")
    if not args.skip_nightly:
        settings = IntelSettings(
            database_url=async_url,
            redis_url=env.get("REDIS_URL", "redis://localhost:6379/0"),
            hmac_key=hmac_key,
        )

        async def nightly() -> dict[str, Any]:
            c = build_container(settings)
            try:
                return await c.analytics.nightly()
            finally:
                await c.close()

        sys.stdout.write(f"nightly: {asyncio.run(nightly())}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
