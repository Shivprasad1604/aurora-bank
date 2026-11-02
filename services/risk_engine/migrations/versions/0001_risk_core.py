"""Assessments, rules + rulesets (seed v1), backtests, model deployments, drift, outbox.

Revision ID: 0001
Revises:
"""

import json

from alembic import op
from sqlalchemy.util import await_only

from risk_engine.domain.rules import SEED_RULES

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE risk.assessments (
  id uuid PRIMARY KEY,
  subject_type varchar(10) NOT NULL CHECK (subject_type IN ('TRANSFER','PAYEE_ADD','LOGIN')),
  subject_id varchar(64) NOT NULL,
  customer_id varchar(64) NOT NULL,
  score integer NOT NULL CHECK (score BETWEEN 0 AND 1000),
  band varchar(8) NOT NULL,
  rule_score integer NOT NULL,
  ml_score integer,
  floor_band varchar(8),
  reasons jsonb NOT NULL,
  features jsonb NOT NULL,
  fired_rules jsonb NOT NULL DEFAULT '[]'::jsonb,
  model_version varchar(40),
  ruleset_version integer NOT NULL,
  shadow_model_version varchar(40),
  shadow_score integer,
  latency_ms integer NOT NULL,
  decision_source varchar(10) NOT NULL DEFAULT 'ENGINE',
  created_at timestamptz NOT NULL
);
CREATE INDEX ix_assessments_subject ON risk.assessments(subject_id);
CREATE INDEX ix_assessments_time ON risk.assessments(created_at);
CREATE INDEX ix_assessments_customer ON risk.assessments(customer_id, created_at);

CREATE TABLE risk.rules (
  id uuid PRIMARY KEY,
  rule_key varchar(8) NOT NULL,
  version integer NOT NULL,
  name varchar(80) NOT NULL,
  description varchar(500) NOT NULL DEFAULT '',
  condition jsonb NOT NULL,
  score_weight integer NOT NULL DEFAULT 0,
  is_hard_floor boolean NOT NULL DEFAULT false,
  floor_band varchar(8),
  status varchar(20) NOT NULL CHECK (status IN ('DRAFT','PENDING_APPROVAL','ACTIVE','RETIRED')),
  maker_id varchar(64),
  checker_id varchar(64),
  backtest_id uuid,
  activated_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (rule_key, version)
);

CREATE TABLE risk.rulesets (
  version integer PRIMARY KEY,
  rule_ids uuid[] NOT NULL,
  activated_at timestamptz NOT NULL,
  activated_by varchar(64) NOT NULL,
  previous_version integer,
  active boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX ux_rulesets_active ON risk.rulesets(active) WHERE active;

CREATE TABLE risk.backtests (
  id uuid PRIMARY KEY,
  rule_id uuid NOT NULL REFERENCES risk.rules(id),
  period_start timestamptz NOT NULL,
  period_end timestamptz NOT NULL,
  alerts_before integer NOT NULL,
  alerts_after integer NOT NULL,
  added_tp integer NOT NULL, added_fp integer NOT NULL,
  removed_tp integer NOT NULL, removed_fp integer NOT NULL,
  details jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE risk.model_deployments (
  id uuid PRIMARY KEY,
  model_name varchar(40) NOT NULL,
  model_version varchar(40) NOT NULL,
  role varchar(12) NOT NULL CHECK (role IN ('CHAMPION','CHALLENGER')),
  status varchar(20) NOT NULL,
  requested_by varchar(64),
  approved_by varchar(64),
  activated_at timestamptz,
  metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE risk.drift_reports (
  id uuid PRIMARY KEY,
  run_at timestamptz NOT NULL,
  model_version varchar(40),
  feature_psi jsonb NOT NULL,
  score_psi double precision,
  alert_rate_by_band jsonb NOT NULL
);

CREATE TABLE risk.outbox (
  id uuid PRIMARY KEY, stream varchar(100) NOT NULL, event_type varchar(100) NOT NULL,
  payload jsonb NOT NULL, headers jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL, published_at timestamptz, attempts integer NOT NULL DEFAULT 0
);
CREATE INDEX ix_risk_outbox_unpublished ON risk.outbox(created_at, id) WHERE published_at IS NULL;

CREATE TABLE risk.processed_events (
  event_id uuid NOT NULL, consumer varchar(100) NOT NULL, processed_at timestamptz NOT NULL,
  PRIMARY KEY (event_id, consumer)
);

CREATE TABLE risk.fraud_labels (
  entity_id varchar(64) PRIMARY KEY,
  label varchar(12) NOT NULL,
  source varchar(10) NOT NULL,
  labelled_at timestamptz NOT NULL
);

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA risk TO pbip_app;
REVOKE UPDATE, DELETE, TRUNCATE ON risk.assessments FROM pbip_app;
"""

DOWNGRADE = r"""
DROP TABLE IF EXISTS risk.fraud_labels, risk.processed_events, risk.outbox, risk.drift_reports,
  risk.model_deployments, risk.backtests, risk.rulesets, risk.rules, risk.assessments;
"""


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def _seed_rules() -> str:
    values = []
    for r in SEED_RULES:
        cond = json.dumps(r["condition"]).replace("'", "''")
        floor = f"'{r['floor_band']}'" if r.get("floor_band") else "NULL"
        values.append(
            f"(gen_random_uuid(), '{r['rule_key']}', 1, '{r['name']}', '{cond}'::jsonb, "
            f"{r.get('score_weight', 0)}, {str(r.get('is_hard_floor', False)).lower()}, "
            f"{floor}, 'ACTIVE', 'seed', 'seed', now())")
    return (
        "INSERT INTO risk.rules (id, rule_key, version, name, condition, score_weight, "
        "is_hard_floor, floor_band, status, maker_id, checker_id, activated_at) VALUES "
        + ",\n".join(values) + ";\n"
        "INSERT INTO risk.rulesets (version, rule_ids, activated_at, activated_by, active) "
        "SELECT 1, array_agg(id ORDER BY rule_key), now(), 'seed', true FROM risk.rules;"
    )


def upgrade() -> None:
    _script(UPGRADE)
    _script(_seed_rules())


def downgrade() -> None:
    _script(DOWNGRADE)
