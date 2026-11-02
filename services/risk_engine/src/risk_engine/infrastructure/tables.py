"""risk schema tables (query side; DDL in migrations)."""

from __future__ import annotations

from typing import Any

from pbip_common.outbox import outbox_table, processed_events_table
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, MetaData, String, Table
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID

metadata = MetaData()
R = "risk"


def _ts(name: str, nullable: bool = False) -> Column[Any]:
    return Column(name, DateTime(timezone=True), nullable=nullable)


assessments = Table(
    "assessments",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("subject_type", String(10), nullable=False),
    Column("subject_id", String(64), nullable=False),
    Column("customer_id", String(64), nullable=False),
    Column("score", Integer, nullable=False),
    Column("band", String(8), nullable=False),
    Column("rule_score", Integer, nullable=False),
    Column("ml_score", Integer),
    Column("floor_band", String(8)),
    Column("reasons", JSONB, nullable=False),
    Column("features", JSONB, nullable=False),
    Column("fired_rules", JSONB, nullable=False),
    Column("model_version", String(40)),
    Column("ruleset_version", Integer, nullable=False),
    Column("shadow_model_version", String(40)),
    Column("shadow_score", Integer),
    Column("latency_ms", Integer, nullable=False),
    Column("decision_source", String(10), nullable=False),
    _ts("created_at"),
    schema=R,
)

rules = Table(
    "rules",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("rule_key", String(8), nullable=False),
    Column("version", Integer, nullable=False),
    Column("name", String(80), nullable=False),
    Column("description", String(500), nullable=False),
    Column("condition", JSONB, nullable=False),
    Column("score_weight", Integer, nullable=False),
    Column("is_hard_floor", Boolean, nullable=False),
    Column("floor_band", String(8)),
    Column("status", String(20), nullable=False),
    Column("maker_id", String(64)),
    Column("checker_id", String(64)),
    Column("backtest_id", UUID(as_uuid=True)),
    _ts("activated_at", True),
    _ts("created_at"),
    schema=R,
)

rulesets = Table(
    "rulesets",
    metadata,
    Column("version", Integer, primary_key=True),
    Column("rule_ids", ARRAY(UUID(as_uuid=True)), nullable=False),
    _ts("activated_at"),
    Column("activated_by", String(64), nullable=False),
    Column("previous_version", Integer),
    Column("active", Boolean, nullable=False),
    schema=R,
)

backtests = Table(
    "backtests",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("rule_id", UUID(as_uuid=True), nullable=False),
    _ts("period_start"),
    _ts("period_end"),
    Column("alerts_before", Integer, nullable=False),
    Column("alerts_after", Integer, nullable=False),
    Column("added_tp", Integer, nullable=False),
    Column("added_fp", Integer, nullable=False),
    Column("removed_tp", Integer, nullable=False),
    Column("removed_fp", Integer, nullable=False),
    Column("details", JSONB, nullable=False),
    _ts("created_at"),
    schema=R,
)

model_deployments = Table(
    "model_deployments",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("model_name", String(40), nullable=False),
    Column("model_version", String(40), nullable=False),
    Column("role", String(12), nullable=False),
    Column("status", String(20), nullable=False),
    Column("requested_by", String(64)),
    Column("approved_by", String(64)),
    _ts("activated_at", True),
    Column("metrics", JSONB, nullable=False),
    _ts("created_at"),
    schema=R,
)

drift_reports = Table(
    "drift_reports",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    _ts("run_at"),
    Column("model_version", String(40)),
    Column("feature_psi", JSONB, nullable=False),
    Column("score_psi", Float),
    Column("alert_rate_by_band", JSONB, nullable=False),
    schema=R,
)

fraud_labels = Table(
    "fraud_labels",
    metadata,
    Column("entity_id", String(64), primary_key=True),
    Column("label", String(12), nullable=False),
    Column("source", String(10), nullable=False),
    _ts("labelled_at"),
    schema=R,
)

approval_requests = Table(
    "approval_requests",
    metadata,
    Column("id", UUID(as_uuid=True), primary_key=True),
    Column("kind", String(20), nullable=False),
    Column("subject_id", String(64), nullable=False),
    Column("summary", String(300), nullable=False),
    Column("payload", JSONB, nullable=False),
    Column("maker_id", String(64), nullable=False),
    Column("status", String(10), nullable=False),
    Column("checker_id", String(64)),
    Column("decision_reason", String(500)),
    _ts("created_at"),
    _ts("decided_at", True),
    schema=R,
)

outbox = outbox_table(metadata, R)
processed_events = processed_events_table(metadata, R)
