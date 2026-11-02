"""SQLAlchemy Core table definitions (query side). DDL lives in Alembic migrations;
`tests/integration/test_migrations.py` asserts the two stay in sync."""

from __future__ import annotations

from typing import Any

from pbip_common.outbox import outbox_table, processed_events_table
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
)
from sqlalchemy.dialects.postgresql import ARRAY, INET, JSONB, UUID

metadata = MetaData()
P = "payments"


def _ts(name: str, nullable: bool = False) -> Column[Any]:
    return Column(name, DateTime(timezone=True), nullable=nullable)


customers_ref = Table(
    "customers_ref",
    metadata,
    Column("customer_id", UUID(as_uuid=True), primary_key=True),
    Column("keycloak_sub", String(64), nullable=False, unique=True),
    Column("display_name", String(120), nullable=False),
    Column("tier", String(20), nullable=False),
    Column("outgoing_frozen", Boolean, nullable=False),
    Column("frozen_reason", String(200)),
    _ts("frozen_at", True),
    _ts("created_at"),
    _ts("updated_at"),
    Column("version", Integer, nullable=False),
    schema=P,
)

customer_profile = Table(
    "customer_profile",
    metadata,
    Column(
        "customer_id",
        UUID(as_uuid=True),
        ForeignKey(f"{P}.customers_ref.customer_id"),
        primary_key=True,
    ),
    Column("dob", Date),
    Column("age_band", String(10)),
    Column("city", String(60)),
    Column("city_tier", Integer),
    Column("employment_type", String(30)),
    Column("income_band", String(20)),
    Column("email_enc", Text),
    Column("phone_enc", Text),
    Column("email_hmac", String(64)),
    Column("phone_hmac", String(64)),
    _ts("created_at"),
    _ts("updated_at"),
    schema=P,
)

accounts = Table(
    "accounts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "customer_id",
        UUID(as_uuid=True),
        ForeignKey(f"{P}.customers_ref.customer_id"),
        nullable=False,
    ),
    Column("account_number_enc", Text, nullable=False),
    Column("account_number_hmac", String(64), nullable=False, unique=True),
    Column("last4", String(4), nullable=False),
    Column("type", String(10), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("status", String(12), nullable=False),
    _ts("opened_at"),
    Column("nickname", String(40)),
    _ts("created_at"),
    _ts("updated_at"),
    Column("version", Integer, nullable=False),
    schema=P,
)

ledger_accounts = Table(
    "ledger_accounts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("kind", String(10), nullable=False),
    Column("account_id", UUID(as_uuid=True), ForeignKey(f"{P}.accounts.id"), unique=True),
    Column("system_code", String(30), unique=True),
    Column("currency", String(3), nullable=False),
    _ts("created_at"),
    schema=P,
)

balances = Table(
    "balances",
    metadata,
    Column(
        "ledger_account_id",
        UUID(as_uuid=True),
        ForeignKey(f"{P}.ledger_accounts.id"),
        primary_key=True,
    ),
    Column("ledger_minor", BigInteger, nullable=False),
    Column("available_minor", BigInteger, nullable=False),
    Column("allow_negative", Boolean, nullable=False),
    Column("version", Integer, nullable=False),
    _ts("updated_at"),
    schema=P,
)

journals = Table(
    "journals",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("type", String(15), nullable=False),
    Column("transfer_id", UUID(as_uuid=True)),
    Column("narrative", String(200), nullable=False),
    Column("channel", String(20), nullable=False),
    Column("merchant", String(120)),
    Column("merchant_code", String(8)),
    Column("category", String(30), nullable=False),
    Column("currency", String(3), nullable=False),
    _ts("posted_at"),
    Column("created_by", String(64), nullable=False),
    schema=P,
)

journal_entries = Table(
    "journal_entries",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("journal_id", UUID(as_uuid=True), ForeignKey(f"{P}.journals.id"), nullable=False),
    Column(
        "ledger_account_id",
        UUID(as_uuid=True),
        ForeignKey(f"{P}.ledger_accounts.id"),
        nullable=False,
    ),
    Column("direction", String(2), nullable=False),
    Column("amount_minor", BigInteger, nullable=False),
    Column("balance_after_minor", BigInteger, nullable=False),
    _ts("posted_at"),
    schema=P,
)

holds = Table(
    "holds",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column(
        "ledger_account_id",
        UUID(as_uuid=True),
        ForeignKey(f"{P}.ledger_accounts.id"),
        nullable=False,
    ),
    Column("transfer_id", UUID(as_uuid=True)),
    Column("amount_minor", BigInteger, nullable=False),
    Column("status", String(10), nullable=False),
    _ts("expires_at"),
    _ts("created_at"),
    _ts("updated_at"),
    schema=P,
)

idempotency_records = Table(
    "idempotency_records",
    metadata,
    Column("customer_id", UUID(as_uuid=True), primary_key=True),
    Column("key", String(128), primary_key=True),
    Column("request_hash", String(64), nullable=False),
    Column("response_status", Integer),
    Column("response_body", JSONB),
    _ts("expires_at"),
    _ts("created_at"),
    schema=P,
)

notifications = Table(
    "notifications",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("customer_id", UUID(as_uuid=True), nullable=False),
    Column("type", String(40), nullable=False),
    Column("title", String(120), nullable=False),
    Column("body", Text, nullable=False),
    Column("channel", String(10), nullable=False),
    _ts("read_at", True),
    Column("related_entity", String(80)),
    _ts("created_at"),
    schema=P,
)

reconciliation_runs = Table(
    "reconciliation_runs",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    _ts("run_at"),
    Column("journals_checked", Integer, nullable=False),
    Column("breaks_found", Integer, nullable=False),
    Column("details", JSONB, nullable=False),
    schema=P,
)

outbox = outbox_table(metadata, P)
processed_events = processed_events_table(metadata, P)

audit_events = Table(
    "audit_events",
    metadata,
    Column("seq", BigInteger, primary_key=True, autoincrement=False),
    Column("id", UUID(as_uuid=True), nullable=False, unique=True),
    _ts("occurred_at"),
    Column("actor_type", String(12), nullable=False),
    Column("actor_id", String(64)),
    Column("action", String(80), nullable=False),
    Column("entity_type", String(40), nullable=False),
    Column("entity_id", String(64)),
    Column("before", JSONB),
    Column("after", JSONB),
    Column("reason", String(500)),
    Column("ip", INET),
    Column("user_agent", String(300)),
    Column("device_id", String(80)),
    Column("trace_id", String(64)),
    Column("prev_hash", String(64), nullable=False),
    Column("hash", String(64), nullable=False),
    schema="audit",
)

__all__ = ["ARRAY", "metadata"]
