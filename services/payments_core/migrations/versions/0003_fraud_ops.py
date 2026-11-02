"""Fraud operations: alerts, cases, actions, labels, payee reputation, staff, approvals.

Revision ID: 0003
Revises: 0002
"""

from alembic import op
from sqlalchemy.util import await_only

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE fraud_ops.staff_ref (
  staff_id varchar(64) PRIMARY KEY,
  keycloak_sub varchar(64) NOT NULL UNIQUE,
  display_name varchar(120) NOT NULL,
  roles text[] NOT NULL,
  queues text[] NOT NULL DEFAULT ARRAY['fraud'],
  linked_customer_id uuid,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE fraud_ops.cases (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  status varchar(20) NOT NULL CHECK (status IN ('OPEN','INVESTIGATING','PENDING_APPROVAL','CLOSED')),
  assignee_id varchar(64),
  priority varchar(10) NOT NULL,
  amount_at_risk_minor bigint NOT NULL DEFAULT 0,
  outcome varchar(12) CHECK (outcome IN ('GENUINE','FRAUD_ATO','SCAM_APP')),
  outcome_notes varchar(2000),
  closed_by varchar(64),
  approved_by varchar(64),
  closed_at timestamptz,
  created_at timestamptz NOT NULL,
  updated_at timestamptz NOT NULL,
  version integer NOT NULL DEFAULT 0
);
CREATE INDEX ix_cases_customer_open ON fraud_ops.cases(customer_id, created_at) WHERE status <> 'CLOSED';

CREATE TABLE fraud_ops.alerts (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  risk_assessment_id uuid,
  transfer_id uuid,
  subject_type varchar(10) NOT NULL DEFAULT 'TRANSFER',
  score integer NOT NULL DEFAULT 0,
  band varchar(8),
  reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
  amount_minor bigint NOT NULL DEFAULT 0,
  priority varchar(10) NOT NULL CHECK (priority IN ('CRITICAL','HIGH','MEDIUM')),
  status varchar(12) NOT NULL CHECK (status IN ('NEW','ASSIGNED','IN_REVIEW','RESOLVED','AUTO_CLOSED')),
  queue varchar(20) NOT NULL DEFAULT 'fraud',
  assigned_to varchar(64),
  sla_pickup_due timestamptz NOT NULL,
  sla_resolve_due timestamptz NOT NULL,
  picked_up_at timestamptz,
  escalated_at timestamptz,
  resolve_breached_at timestamptz,
  customer_response varchar(10) NOT NULL DEFAULT 'NONE' CHECK (customer_response IN ('NONE','CONFIRMED','NOT_ME')),
  customer_responded_at timestamptz,
  case_id uuid REFERENCES fraud_ops.cases(id),
  source_event_id uuid UNIQUE,
  resolved_at timestamptz,
  created_at timestamptz NOT NULL,
  updated_at timestamptz NOT NULL,
  version integer NOT NULL DEFAULT 0
);
CREATE INDEX ix_alerts_queue ON fraud_ops.alerts(queue, status, priority, created_at);
CREATE INDEX ix_alerts_customer ON fraud_ops.alerts(customer_id, created_at DESC);
CREATE INDEX ix_alerts_sla ON fraud_ops.alerts(sla_pickup_due) WHERE status IN ('NEW','ASSIGNED','IN_REVIEW');

CREATE TABLE fraud_ops.case_events (
  id uuid PRIMARY KEY,
  case_id uuid NOT NULL REFERENCES fraud_ops.cases(id),
  type varchar(40) NOT NULL,
  actor_id varchar(64) NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  occurred_at timestamptz NOT NULL
);
CREATE INDEX ix_case_events ON fraud_ops.case_events(case_id, occurred_at);

CREATE TABLE fraud_ops.case_actions (
  id uuid PRIMARY KEY,
  case_id uuid NOT NULL REFERENCES fraud_ops.cases(id),
  action varchar(20) NOT NULL CHECK (action IN ('RELEASE_PAYMENT','REJECT_PAYMENT','BLOCK_PAYEE',
                                                'FREEZE','UNFREEZE','REIMBURSE')),
  params jsonb NOT NULL DEFAULT '{}'::jsonb,
  status varchar(20) NOT NULL CHECK (status IN ('PENDING_APPROVAL','EXECUTED','REJECTED')),
  maker_id varchar(64) NOT NULL,
  checker_id varchar(64),
  idempotency_key varchar(128),
  created_at timestamptz NOT NULL,
  executed_at timestamptz,
  UNIQUE (case_id, idempotency_key)
);

CREATE TABLE fraud_ops.fraud_labels (
  id uuid PRIMARY KEY,
  entity_type varchar(12) NOT NULL,
  entity_id varchar(64) NOT NULL,
  label varchar(12) NOT NULL CHECK (label IN ('GENUINE','FRAUD_ATO','SCAM_APP')),
  source varchar(10) NOT NULL CHECK (source IN ('ANALYST','CUSTOMER','SYNTHETIC')),
  case_id uuid,
  labelled_at timestamptz NOT NULL,
  UNIQUE (entity_type, entity_id, source)
);

CREATE TABLE fraud_ops.payee_reputation (
  account_number_hmac varchar(64) NOT NULL,
  bank_code varchar(11) NOT NULL,
  confirmed_reports integer NOT NULL DEFAULT 0,
  last_reported_at timestamptz,
  blocked boolean NOT NULL DEFAULT false,
  PRIMARY KEY (account_number_hmac, bank_code)
);

CREATE TABLE fraud_ops.approval_requests (
  id uuid PRIMARY KEY,
  kind varchar(20) NOT NULL CHECK (kind IN ('CASE_CLOSE','REIMBURSE','UNFREEZE')),
  case_id uuid NOT NULL REFERENCES fraud_ops.cases(id),
  action_id uuid,
  summary varchar(300) NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  maker_id varchar(64) NOT NULL,
  status varchar(10) NOT NULL CHECK (status IN ('PENDING','APPROVED','REJECTED')),
  checker_id varchar(64),
  created_at timestamptz NOT NULL,
  decided_at timestamptz
);
CREATE UNIQUE INDEX ux_fraud_approvals_open ON fraud_ops.approval_requests(kind, case_id)
  WHERE status = 'PENDING';

CREATE TABLE fraud_ops.processed_events (
  event_id uuid NOT NULL, consumer varchar(100) NOT NULL, processed_at timestamptz NOT NULL,
  PRIMARY KEY (event_id, consumer)
);

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA fraud_ops TO pbip_app;
REVOKE UPDATE, DELETE, TRUNCATE ON fraud_ops.case_events FROM pbip_app;
"""

DOWNGRADE = r"""
DROP TABLE IF EXISTS fraud_ops.processed_events, fraud_ops.approval_requests,
  fraud_ops.payee_reputation, fraud_ops.fraud_labels, fraud_ops.case_actions,
  fraud_ops.case_events, fraud_ops.alerts, fraud_ops.cases, fraud_ops.staff_ref;
"""


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    _script(UPGRADE)


def downgrade() -> None:
    _script(DOWNGRADE)
