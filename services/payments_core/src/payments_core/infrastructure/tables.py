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

payees = Table(
    "payees",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("customer_id", UUID(as_uuid=True), nullable=False),
    Column("display_name", String(70), nullable=False),
    Column("account_number_enc", Text, nullable=False),
    Column("account_number_hmac", String(64), nullable=False),
    Column("last4", String(4), nullable=False),
    Column("bank_code", String(11), nullable=False),
    Column("is_internal", Boolean, nullable=False),
    Column("internal_account_id", UUID(as_uuid=True)),
    Column("name_check_result", String(12), nullable=False),
    Column("name_check_score", Integer, nullable=False),
    Column("matched_name_masked", String(80)),
    Column("no_match_acknowledged", Boolean, nullable=False),
    Column("status", String(10), nullable=False),
    _ts("cooling_until", True),
    _ts("deleted_at", True),
    _ts("created_at"),
    _ts("updated_at"),
    Column("version", Integer, nullable=False),
    schema=P,
)

transfers = Table(
    "transfers",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("customer_id", UUID(as_uuid=True), nullable=False),
    Column("idempotency_key", String(128), nullable=False),
    Column("request_hash", String(64), nullable=False),
    Column("type", String(10), nullable=False),
    Column("source_account_id", UUID(as_uuid=True), nullable=False),
    Column("destination_account_id", UUID(as_uuid=True)),
    Column("payee_id", UUID(as_uuid=True)),
    Column("amount_minor", BigInteger, nullable=False),
    Column("fee_minor", BigInteger, nullable=False),
    Column("tax_minor", BigInteger, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("reference", String(35), nullable=False),
    Column("status", String(16), nullable=False),
    Column("risk_assessment_id", UUID(as_uuid=True)),
    Column("risk_band", String(8)),
    Column("risk_score", Integer),
    Column("risk_reasons", JSONB),
    Column("risk_decision_source", String(10)),
    _ts("risk_scored_at", True),
    Column("scam_questionnaire", JSONB),
    Column("challenge_id", UUID(as_uuid=True)),
    Column("hold_id", UUID(as_uuid=True)),
    Column("network_ref", String(64)),
    Column("failure_code", String(40)),
    Column("device_id", String(80)),
    Column("ip_address", INET),
    Column("city", String(60)),
    _ts("completed_at", True),
    _ts("created_at"),
    _ts("updated_at"),
    Column("version", Integer, nullable=False),
    schema=P,
)

transfer_events = Table(
    "transfer_events",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("transfer_id", UUID(as_uuid=True), nullable=False),
    Column("from_status", String(16)),
    Column("to_status", String(16), nullable=False),
    Column("reason", String(200)),
    Column("actor", String(64), nullable=False),
    _ts("occurred_at"),
    schema=P,
)

auth_challenges = Table(
    "auth_challenges",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("customer_id", UUID(as_uuid=True), nullable=False),
    Column("purpose", String(20), nullable=False),
    Column("subject_id", UUID(as_uuid=True), nullable=False),
    Column("binding_hash", String(64), nullable=False),
    Column("code_hash", String(64), nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("max_attempts", Integer, nullable=False),
    Column("resend_count", Integer, nullable=False),
    _ts("last_sent_at"),
    _ts("expires_at"),
    _ts("consumed_at", True),
    _ts("created_at"),
    schema=P,
)

limit_policies = Table(
    "limit_policies",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("tier", String(20), nullable=False),
    Column("limit_type", String(20), nullable=False),
    Column("amount_minor", BigInteger),
    Column("count", Integer),
    Column("active", Boolean, nullable=False),
    _ts("effective_from"),
    schema=P,
)

external_accounts = Table(
    "external_accounts",
    metadata,
    Column("bank_code", String(11), primary_key=True),
    Column("account_number_hmac", String(64), primary_key=True),
    Column("account_number_enc", Text, nullable=False),
    Column("holder_name", String(120), nullable=False),
    Column("status", String(10), nullable=False),
    Column("is_mule", Boolean, nullable=False),
    schema="network",
)

network_payments = Table(
    "network_payments",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("network_ref", String(64), nullable=False, unique=True),
    Column("originator_ref", String(64), nullable=False, unique=True),
    Column("amount_minor", BigInteger, nullable=False),
    Column("bank_code", String(11), nullable=False),
    Column("account_number_hmac", String(64), nullable=False),
    Column("status", String(10), nullable=False),
    Column("planned_outcome", String(10), nullable=False),
    _ts("settle_at"),
    Column("callback_url", Text, nullable=False),
    Column("callback_attempts", Integer, nullable=False),
    _ts("callback_delivered_at", True),
    Column("reject_reason", String(60)),
    _ts("received_at"),
    _ts("settled_at", True),
    schema="network",
)

FO = "fraud_ops"

staff_ref = Table(
    "staff_ref",
    metadata,
    Column("staff_id", String(64), primary_key=True),
    Column("keycloak_sub", String(64), nullable=False, unique=True),
    Column("display_name", String(120), nullable=False),
    Column("roles", ARRAY(Text), nullable=False),
    Column("queues", ARRAY(Text), nullable=False),
    Column("linked_customer_id", UUID(as_uuid=True)),
    _ts("created_at"),
    schema=FO,
)

cases = Table(
    "cases",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("customer_id", UUID(as_uuid=True), nullable=False),
    Column("status", String(20), nullable=False),
    Column("assignee_id", String(64)),
    Column("priority", String(10), nullable=False),
    Column("amount_at_risk_minor", BigInteger, nullable=False),
    Column("outcome", String(12)),
    Column("outcome_notes", String(2000)),
    Column("closed_by", String(64)),
    Column("approved_by", String(64)),
    _ts("closed_at", True),
    _ts("created_at"),
    _ts("updated_at"),
    Column("version", Integer, nullable=False),
    schema=FO,
)

alerts = Table(
    "alerts",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("customer_id", UUID(as_uuid=True), nullable=False),
    Column("risk_assessment_id", UUID(as_uuid=True)),
    Column("transfer_id", UUID(as_uuid=True)),
    Column("subject_type", String(10), nullable=False),
    Column("score", Integer, nullable=False),
    Column("band", String(8)),
    Column("reasons", JSONB, nullable=False),
    Column("amount_minor", BigInteger, nullable=False),
    Column("priority", String(10), nullable=False),
    Column("status", String(12), nullable=False),
    Column("queue", String(20), nullable=False),
    Column("assigned_to", String(64)),
    _ts("sla_pickup_due"),
    _ts("sla_resolve_due"),
    _ts("picked_up_at", True),
    _ts("escalated_at", True),
    _ts("resolve_breached_at", True),
    Column("customer_response", String(10), nullable=False),
    _ts("customer_responded_at", True),
    Column("case_id", UUID(as_uuid=True)),
    Column("source_event_id", UUID(as_uuid=True)),
    _ts("resolved_at", True),
    _ts("created_at"),
    _ts("updated_at"),
    Column("version", Integer, nullable=False),
    schema=FO,
)

case_events = Table(
    "case_events",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("case_id", UUID(as_uuid=True), nullable=False),
    Column("type", String(40), nullable=False),
    Column("actor_id", String(64), nullable=False),
    Column("payload", JSONB, nullable=False),
    _ts("occurred_at"),
    schema=FO,
)

case_actions = Table(
    "case_actions",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("case_id", UUID(as_uuid=True), nullable=False),
    Column("action", String(20), nullable=False),
    Column("params", JSONB, nullable=False),
    Column("status", String(20), nullable=False),
    Column("maker_id", String(64), nullable=False),
    Column("checker_id", String(64)),
    Column("idempotency_key", String(128)),
    _ts("created_at"),
    _ts("executed_at", True),
    schema=FO,
)

fraud_labels = Table(
    "fraud_labels",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("entity_type", String(12), nullable=False),
    Column("entity_id", String(64), nullable=False),
    Column("label", String(12), nullable=False),
    Column("source", String(10), nullable=False),
    Column("case_id", UUID(as_uuid=True)),
    _ts("labelled_at"),
    schema=FO,
)

payee_reputation = Table(
    "payee_reputation",
    metadata,
    Column("account_number_hmac", String(64), primary_key=True),
    Column("bank_code", String(11), primary_key=True),
    Column("confirmed_reports", Integer, nullable=False),
    _ts("last_reported_at", True),
    Column("blocked", Boolean, nullable=False),
    schema=FO,
)

fo_approvals = Table(
    "approval_requests",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("kind", String(20), nullable=False),
    Column("case_id", UUID(as_uuid=True), nullable=False),
    Column("action_id", UUID(as_uuid=True)),
    Column("summary", String(300), nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("maker_id", String(64), nullable=False),
    Column("status", String(10), nullable=False),
    Column("checker_id", String(64)),
    _ts("created_at"),
    _ts("decided_at", True),
    schema=FO,
)

fo_processed_events = processed_events_table(metadata, FO)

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

__all__ = ["metadata"]
