"""`pbip-risk-seed`: replay the generated history into a feature store (dev/demo).

Uses exactly the update API the stream consumers use, so the online store ends up in the same
state live traffic would have produced. Mule accounts get reputation reports from the labels.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import polars as pl
import redis.asyncio as aioredis
from pbip_common.crypto import hmac_hex
from pbip_features import FeatureStore, RedisStore


def _events(data: Path) -> list[tuple[float, int, str, dict[str, Any]]]:
    """All history as (ts, order, kind, row), in time order (order breaks ties)."""
    out: list[tuple[float, int, str, dict[str, Any]]] = []
    for row in pl.read_parquet(data / "logins.parquet").iter_rows(named=True):
        out.append((row["occurred_at"].timestamp(), 0, "login", row))
    for row in pl.read_parquet(data / "password_changes.parquet").iter_rows(named=True):
        out.append((row["occurred_at"].timestamp(), 1, "password", row))
    for row in pl.read_parquet(data / "transfers.parquet").iter_rows(named=True):
        out.append((row["occurred_at"].timestamp(), 2, "transfer", row))
    out.sort(key=lambda e: (e[0], e[1]))
    return out


async def replay(store: FeatureStore, data: Path, hmac_key: bytes) -> dict[str, int]:
    customers = pl.read_parquet(data / "customers.parquet")
    for c in customers.iter_rows(named=True):
        await store.set_customer(
            c["customer_id"], c["joined_at"].timestamp(), c["city"], int(c["usual_login_hour"])
        )
        await store.record_login(
            c["customer_id"], c["joined_at"].timestamp(), c["primary_device"], c["city"], True
        )
    payees = pl.read_parquet(data / "payees.parquet")
    keys: dict[str, str] = {}
    for p in payees.iter_rows(named=True):
        key = f"{hmac_hex(hmac_key, 'acct:' + p['account_number'])}:{p['bank_code']}"
        keys[p["payee_id"]] = key
        await store.record_payee(
            p["payee_id"], p["created_at"].timestamp(), p["name_check_result"], key
        )
    n = 0
    for _, _, kind, row in _events(data):
        n += 1
        if kind == "login":
            await store.record_login(
                row["customer_id"],
                row["occurred_at"].timestamp(),
                row["device_id"],
                row["city"],
                row["success"],
            )
        elif kind == "password":
            await store.record_password_change(row["customer_id"], row["occurred_at"].timestamp())
        else:
            await store.record_outgoing(
                row["customer_id"],
                row["occurred_at"].timestamp(),
                row["amount_minor"],
                row["payee_id"],
                row["transfer_id"],
            )
    # Latest available balance per account.
    tx = pl.read_parquet(data / "transactions.parquet").sort("occurred_at")
    last = tx.group_by("account_id").agg(
        pl.col("customer_id").last(), pl.col("balance_after_minor").last()
    )
    for r in last.iter_rows(named=True):
        await store.record_balance(r["customer_id"], r["account_id"], r["balance_after_minor"])
    # Reputation: confirmed fraud reports per receiving account (distinct victims).
    transfers = pl.read_parquet(data / "transfers.parquet").filter(pl.col("is_fraud"))
    victims: dict[str, set[str]] = defaultdict(set)
    for r in transfers.iter_rows(named=True):
        if r["payee_id"] in keys:
            victims[keys[r["payee_id"]]].add(r["customer_id"])
    for key, who in victims.items():
        if len(who) >= 2:
            await store.add_reputation_report(key, len(who))
    return {"customers": customers.height, "events": n, "reported_accounts": len(victims)}


DEV_HMAC_KEY = "dev-only-hmac-key-change-me-0123456789"


def _env_value(path: Path, key: str) -> str | None:
    """One KEY=value from an env file (no quoting rules needed for the keys we write)."""
    if not path.exists():
        return None
    for line in path.read_text("utf-8").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip() or None
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pbip-risk-seed")
    ap.add_argument("--data", type=Path, default=Path("data/out"))
    ap.add_argument("--redis", default=None, help="default: REDIS_URL from --env-file")
    ap.add_argument("--env-file", type=Path, default=Path("infra/compose/.env"))
    ap.add_argument("--hmac-key", default=None, help="default: PBIP_HMAC_KEY from --env-file")
    args = ap.parse_args(argv)
    # Account keys must use the same HMAC key as the running services, or every feature keyed on
    # an account would silently never match. Fall back to the published dev key (local stack).
    hmac_key = args.hmac_key or _env_value(args.env_file, "PBIP_HMAC_KEY") or DEV_HMAC_KEY
    redis_url = args.redis or _env_value(args.env_file, "REDIS_URL") or "redis://localhost:6379/0"

    async def run() -> dict[str, int]:
        r = aioredis.from_url(redis_url)
        try:
            async for key in r.scan_iter("rf:*", count=1000):
                await r.delete(key)
            return await replay(RedisStore(r), args.data, hmac_key.encode())
        finally:
            await r.aclose()

    sys.stdout.write(f"risk features seeded: {asyncio.run(run())}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
