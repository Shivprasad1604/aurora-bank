"""Bulk-load the synthetic dataset into payments_core (dev/demo only).

Loads customers, profiles, accounts (encrypted numbers), ledger accounts, opening balances
(SEED_FUNDING journals) and the full history as balanced journals using COPY. Runs as the
admin role with `session_replication_role = replica` to skip the per-row balance trigger for
speed; reconciliation then proves every journal balances and every balance equals Σ entries.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import asyncpg
import polars as pl
import structlog
from pbip_common.categories import default_categoriser
from pbip_common.crypto import EnvelopeCipher, hmac_hex

log = structlog.get_logger(__name__)

SYSTEM_FOR_CHANNEL = {
    "SALARY": "SEED_FUNDING",
    "PENSION": "SEED_FUNDING",
    "UPI_IN": "SEED_FUNDING",
    "INTEREST": "SEED_FUNDING",
}


@dataclass
class LoadStats:
    customers: int = 0
    accounts: int = 0
    journals: int = 0
    entries: int = 0


def _uuid(value: str) -> uuid.UUID:
    return uuid.UUID(value)


class _Ids:
    """Deterministic UUIDv7-shaped ids for derived rows (stable across reloads of a dataset)."""

    def __init__(self) -> None:
        self._n = 0

    def at(self, ts: datetime) -> uuid.UUID:
        self._n += 1
        ms = int(ts.timestamp() * 1000) & 0xFFFF_FFFF_FFFF
        value = (
            (ms << 80) | (0x7 << 76) | ((self._n & 0xFFF) << 64) | (0b10 << 62) | (self._n << 12)
        )
        return uuid.UUID(int=value & ((1 << 128) - 1))


async def load_dataset(
    admin_dsn: str, data_dir: Path, cipher: EnvelopeCipher, hmac_key: bytes, *, reset: bool = False
) -> LoadStats:
    conn: asyncpg.Connection = await asyncpg.connect(admin_dsn)
    try:
        existing = await conn.fetchval("SELECT count(*) FROM payments.customers_ref")
        if existing and not reset:
            raise SystemExit("payments_core already seeded; rerun with --reset to reload")
        if existing:
            await _reset(conn)
        await _ensure_system_accounts(conn)
        stats = LoadStats()
        async with conn.transaction():
            await conn.execute("SET LOCAL session_replication_role = replica")
            await _load(conn, data_dir, cipher, hmac_key, stats)
        return stats
    finally:
        await conn.close()


async def _reset(conn: asyncpg.Connection) -> None:
    """Empty all payments_core data but keep system ledger accounts (services cache their ids)."""
    log.info("seed_reset")
    tables = await conn.fetch(
        "SELECT schemaname || '.' || tablename AS t FROM pg_tables "
        "WHERE schemaname IN ('payments','fraud_ops','audit','network') "
        "AND tablename NOT IN ('alembic_version', 'ledger_accounts', 'balances', 'accounts', "
        "'customer_profile', 'customers_ref')"
    )
    names = ", ".join(r["t"] for r in tables)
    async with conn.transaction():
        await conn.execute("SET LOCAL session_replication_role = replica")
        await conn.execute(f"TRUNCATE {names}")
        await conn.execute("""
            DELETE FROM payments.balances b USING payments.ledger_accounts l
             WHERE b.ledger_account_id = l.id AND l.kind = 'CUSTOMER';
            DELETE FROM payments.ledger_accounts WHERE kind = 'CUSTOMER';
            UPDATE payments.balances SET ledger_minor = 0, available_minor = 0, version = 0;
            DELETE FROM payments.accounts;
            DELETE FROM payments.customer_profile;
            DELETE FROM payments.customers_ref;
        """)
    await _ensure_system_accounts(conn)


async def _ensure_system_accounts(conn: asyncpg.Connection) -> None:
    await conn.execute("""
        INSERT INTO payments.ledger_accounts (id, kind, system_code, currency)
        SELECT gen_random_uuid(), 'SYSTEM', code, 'INR'
        FROM unnest(ARRAY['NETWORK_CLEARING','SUSPENSE','FEES_INCOME','GST_PAYABLE',
                          'FRAUD_WRITE_OFF','SEED_FUNDING']) AS code
        WHERE NOT EXISTS (SELECT 1 FROM payments.ledger_accounts l WHERE l.system_code = code);
        INSERT INTO payments.balances
               (ledger_account_id, ledger_minor, available_minor, allow_negative)
        SELECT l.id, 0, 0, true FROM payments.ledger_accounts l
        WHERE l.kind = 'SYSTEM'
          AND NOT EXISTS (SELECT 1 FROM payments.balances b WHERE b.ledger_account_id = l.id);
    """)


async def _load(
    conn: asyncpg.Connection,
    data_dir: Path,
    cipher: EnvelopeCipher,
    hmac_key: bytes,
    stats: LoadStats,
) -> None:
    customers = pl.read_parquet(data_dir / "customers.parquet")
    accounts = pl.read_parquet(data_dir / "accounts.parquet")
    txns = pl.read_parquet(data_dir / "transactions.parquet")
    now = datetime.now(UTC)
    system = {
        r["system_code"]: r["id"]
        for r in await conn.fetch(
            "SELECT id, system_code FROM payments.ledger_accounts WHERE kind = 'SYSTEM'"
        )
    }

    await conn.copy_records_to_table(
        "customers_ref",
        schema_name="payments",
        columns=[
            "customer_id",
            "keycloak_sub",
            "display_name",
            "tier",
            "outgoing_frozen",
            "created_at",
            "updated_at",
            "version",
        ],
        records=[
            (
                _uuid(c["customer_id"]),
                c["customer_id"],
                c["display_name"],
                c["tier"],
                False,
                c["joined_at"],
                now,
                0,
            )
            for c in customers.iter_rows(named=True)
        ],
    )
    await conn.copy_records_to_table(
        "customer_profile",
        schema_name="payments",
        columns=[
            "customer_id",
            "dob",
            "age_band",
            "city",
            "city_tier",
            "employment_type",
            "income_band",
            "email_enc",
            "phone_enc",
            "email_hmac",
            "phone_hmac",
            "created_at",
            "updated_at",
        ],
        records=[
            (
                _uuid(c["customer_id"]),
                datetime.fromisoformat(c["dob"]).date(),
                c["age_band"],
                c["city"],
                c["city_tier"],
                c["employment_type"],
                c["income_band"],
                cipher.encrypt(c["email"]),
                cipher.encrypt(c["phone"]),
                hmac_hex(hmac_key, f"email:{c['email'].lower()}"),
                hmac_hex(hmac_key, f"phone:{c['phone']}"),
                now,
                now,
            )
            for c in customers.iter_rows(named=True)
        ],
    )
    stats.customers = customers.height

    ids = _Ids()
    ledger_of: dict[str, uuid.UUID] = {}
    acct_rows, la_rows = [], []
    for a in accounts.iter_rows(named=True):
        lid = ids.at(a["opened_at"])
        ledger_of[a["account_id"]] = lid
        acct_rows.append(
            (
                _uuid(a["account_id"]),
                _uuid(a["customer_id"]),
                cipher.encrypt(a["account_number"], aad=b"account"),
                hmac_hex(hmac_key, f"acct:{a['account_number']}"),
                a["account_number"][-4:],
                a["type"],
                "INR",
                "ACTIVE",
                a["opened_at"],
                a["nickname"],
                now,
                now,
                0,
            )
        )
        la_rows.append((lid, "CUSTOMER", _uuid(a["account_id"]), None, "INR", now))
    await conn.copy_records_to_table(
        "accounts",
        schema_name="payments",
        columns=[
            "id",
            "customer_id",
            "account_number_enc",
            "account_number_hmac",
            "last4",
            "type",
            "currency",
            "status",
            "opened_at",
            "nickname",
            "created_at",
            "updated_at",
            "version",
        ],
        records=acct_rows,
    )
    await conn.copy_records_to_table(
        "ledger_accounts",
        schema_name="payments",
        columns=["id", "kind", "account_id", "system_code", "currency", "created_at"],
        records=la_rows,
    )
    stats.accounts = accounts.height

    cat = default_categoriser()
    journals: list[tuple[Any, ...]] = []
    entries: list[tuple[Any, ...]] = []
    sys_bal: dict[uuid.UUID, int] = defaultdict(int)
    cust_bal: dict[uuid.UUID, int] = {}

    def entry(
        jid: uuid.UUID,
        lid: uuid.UUID,
        direction: str,
        amount: int,
        ts: datetime,
        after: int | None = None,
    ) -> None:
        delta = amount if direction == "CR" else -amount
        if after is None:  # system account: running balance computed here
            sys_bal[lid] += delta
            after = sys_bal[lid]
        else:
            # Entries are not visited chronologically, so the final balance is the sum of
            # deltas; per-entry `after` comes from the generator's time-ordered replay.
            cust_bal[lid] = cust_bal.get(lid, 0) + delta
        entries.append((ids.at(ts), jid, lid, direction, amount, after, ts))

    first_ts = txns["occurred_at"].min()
    opening_at = (first_ts if isinstance(first_ts, datetime) else now) - timedelta(days=1)
    for a in accounts.iter_rows(named=True):
        amount = a["opening_balance_minor"]
        cust_bal.setdefault(ledger_of[a["account_id"]], 0)
        if amount <= 0:
            continue
        jid = ids.at(opening_at)
        journals.append(
            (
                jid,
                "SEED",
                None,
                "Opening balance",
                "SEED",
                None,
                None,
                "Other",
                "INR",
                opening_at,
                "seed",
            )
        )
        entry(jid, system["SEED_FUNDING"], "DR", amount, opening_at)
        entry(jid, ledger_of[a["account_id"]], "CR", amount, opening_at, amount)

    by_transfer: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in txns.iter_rows(named=True):
        if t["transfer_id"]:
            by_transfer[t["transfer_id"]].append(t)
            continue
        ts, lid, amount = t["occurred_at"], ledger_of[t["account_id"]], t["amount_minor"]
        counter = system[SYSTEM_FOR_CHANNEL.get(t["channel"], "NETWORK_CLEARING")]
        jid = ids.at(ts)
        journals.append(
            (
                jid,
                "SEED",
                None,
                (t["merchant"] or t["channel"])[:200],
                t["channel"],
                t["merchant"],
                t["merchant_code"] or None,
                cat.categorise(t["merchant_code"] or None, t["channel"]),
                "INR",
                ts,
                "seed",
            )
        )
        if t["direction"] == "DR":
            entry(jid, lid, "DR", amount, ts, t["balance_after_minor"])
            entry(jid, counter, "CR", amount, ts)
        else:
            entry(jid, counter, "DR", amount, ts)
            entry(jid, lid, "CR", amount, ts, t["balance_after_minor"])

    for tid, rows in by_transfer.items():
        main = next(r for r in rows if r["direction"] == "DR" and r["channel"] == "TRANSFER")
        fee = next((r for r in rows if r["channel"] == "FEE"), None)
        credit = next((r for r in rows if r["direction"] == "CR"), None)
        ts, amount = main["occurred_at"], main["amount_minor"]
        jid = ids.at(ts)
        journals.append(
            (
                jid,
                "TRANSFER",
                _uuid(tid),
                f"To {main['merchant']}"[:200],
                "TRANSFER",
                main["merchant"],
                None,
                "Transfers",
                "INR",
                ts,
                "seed",
            )
        )
        entry(jid, ledger_of[main["account_id"]], "DR", amount, ts, main["balance_after_minor"])
        if credit is not None:
            entry(
                jid,
                ledger_of[credit["account_id"]],
                "CR",
                amount,
                ts,
                credit["balance_after_minor"],
            )
        else:
            entry(jid, system["NETWORK_CLEARING"], "CR", amount, ts)
        if fee is not None:
            fj = ids.at(ts)
            gst = round(fee["amount_minor"] * 18 / 118)
            journals.append(
                (
                    fj,
                    "FEE",
                    _uuid(tid),
                    "Transfer fee incl. GST",
                    "FEE",
                    None,
                    None,
                    "Other",
                    "INR",
                    ts,
                    "seed",
                )
            )
            entry(
                fj,
                ledger_of[fee["account_id"]],
                "DR",
                fee["amount_minor"],
                ts,
                fee["balance_after_minor"],
            )
            entry(fj, system["FEES_INCOME"], "CR", fee["amount_minor"] - gst, ts)
            entry(fj, system["GST_PAYABLE"], "CR", gst, ts)

    await conn.copy_records_to_table(
        "journals",
        schema_name="payments",
        columns=[
            "id",
            "type",
            "transfer_id",
            "narrative",
            "channel",
            "merchant",
            "merchant_code",
            "category",
            "currency",
            "posted_at",
            "created_by",
        ],
        records=journals,
    )
    await conn.copy_records_to_table(
        "journal_entries",
        schema_name="payments",
        columns=[
            "id",
            "journal_id",
            "ledger_account_id",
            "direction",
            "amount_minor",
            "balance_after_minor",
            "posted_at",
        ],
        records=entries,
    )
    stats.journals, stats.entries = len(journals), len(entries)

    await conn.copy_records_to_table(
        "balances",
        schema_name="payments",
        columns=[
            "ledger_account_id",
            "ledger_minor",
            "available_minor",
            "allow_negative",
            "version",
            "updated_at",
        ],
        records=[(lid, bal, bal, False, 0, now) for lid, bal in cust_bal.items()],
    )
    for lid, bal in sys_bal.items():
        await conn.execute(
            "UPDATE payments.balances SET ledger_minor = $1, available_minor = $1 "
            "WHERE ledger_account_id = $2",
            bal,
            lid,
        )
    log.info("seed_loaded", **stats.__dict__)
