"""Payees, transfers, OTP challenges, limits and the mock interbank network.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
from sqlalchemy.util import await_only

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE payments.payees (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL REFERENCES payments.customers_ref(customer_id),
  display_name varchar(70) NOT NULL,
  account_number_enc text NOT NULL,
  account_number_hmac varchar(64) NOT NULL,
  last4 varchar(4) NOT NULL,
  bank_code varchar(11) NOT NULL,
  is_internal boolean NOT NULL,
  internal_account_id uuid REFERENCES payments.accounts(id),
  name_check_result varchar(12) NOT NULL,
  name_check_score integer NOT NULL,
  matched_name_masked varchar(80),
  no_match_acknowledged boolean NOT NULL DEFAULT false,
  status varchar(10) NOT NULL CHECK (status IN ('PENDING','COOLING','ACTIVE','DELETED')),
  cooling_until timestamptz,
  deleted_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  version integer NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX ux_payees_customer_account ON payments.payees(customer_id, account_number_hmac, bank_code)
  WHERE status <> 'DELETED';
CREATE INDEX ix_payees_customer ON payments.payees(customer_id, status);
CREATE INDEX ix_payees_cooling ON payments.payees(cooling_until) WHERE status = 'COOLING';
CREATE INDEX ix_payees_account ON payments.payees(account_number_hmac, bank_code);

CREATE TABLE payments.transfers (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL REFERENCES payments.customers_ref(customer_id),
  idempotency_key varchar(128) NOT NULL,
  request_hash varchar(64) NOT NULL,
  type varchar(10) NOT NULL CHECK (type IN ('OWN','INTERNAL','EXTERNAL')),
  source_account_id uuid NOT NULL REFERENCES payments.accounts(id),
  destination_account_id uuid REFERENCES payments.accounts(id),
  payee_id uuid REFERENCES payments.payees(id),
  amount_minor bigint NOT NULL CHECK (amount_minor > 0),
  fee_minor bigint NOT NULL DEFAULT 0 CHECK (fee_minor >= 0),
  tax_minor bigint NOT NULL DEFAULT 0 CHECK (tax_minor >= 0),
  currency char(3) NOT NULL DEFAULT 'INR',
  reference varchar(35) NOT NULL DEFAULT '',
  status varchar(16) NOT NULL,
  risk_assessment_id uuid,
  risk_band varchar(8),
  risk_score integer,
  risk_reasons jsonb,
  risk_decision_source varchar(10),
  risk_scored_at timestamptz,
  scam_questionnaire jsonb,
  challenge_id uuid,
  hold_id uuid,
  network_ref varchar(64),
  failure_code varchar(40),
  device_id varchar(80),
  ip_address inet,
  city varchar(60),
  completed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  version integer NOT NULL DEFAULT 0,
  UNIQUE (customer_id, idempotency_key)
);
CREATE INDEX ix_transfers_customer_time ON payments.transfers(customer_id, created_at DESC, id DESC);
CREATE INDEX ix_transfers_payee ON payments.transfers(payee_id, created_at);
CREATE INDEX ix_transfers_inflight ON payments.transfers(status, updated_at)
  WHERE status IN ('FUNDS_RESERVED','SENT_TO_NETWORK');

CREATE TABLE payments.transfer_events (
  id uuid PRIMARY KEY,
  transfer_id uuid NOT NULL REFERENCES payments.transfers(id),
  from_status varchar(16),
  to_status varchar(16) NOT NULL,
  reason varchar(200),
  actor varchar(64) NOT NULL,
  occurred_at timestamptz NOT NULL
);
CREATE INDEX ix_transfer_events ON payments.transfer_events(transfer_id, occurred_at);

CREATE TABLE payments.auth_challenges (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  purpose varchar(20) NOT NULL CHECK (purpose IN ('TRANSFER_CONFIRM','PAYEE_ADD')),
  subject_id uuid NOT NULL,
  binding_hash char(64) NOT NULL,
  code_hash char(64) NOT NULL,
  attempts integer NOT NULL DEFAULT 0,
  max_attempts integer NOT NULL DEFAULT 3,
  resend_count integer NOT NULL DEFAULT 0,
  last_sent_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  consumed_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_challenges_subject ON payments.auth_challenges(subject_id);

CREATE TABLE payments.limit_policies (
  id uuid PRIMARY KEY,
  tier varchar(20) NOT NULL,
  limit_type varchar(20) NOT NULL,
  amount_minor bigint,
  count integer,
  active boolean NOT NULL DEFAULT true,
  effective_from timestamptz NOT NULL DEFAULT now()
);
INSERT INTO payments.limit_policies (id, tier, limit_type, amount_minor, count)
SELECT gen_random_uuid(), tier, lt, amt, cnt FROM
  (VALUES ('PER_TXN', 20000000, NULL), ('DAILY_AMOUNT', 50000000, NULL),
          ('DAILY_COUNT', NULL, 50), ('COOLING_PAYEE_24H', 5000000, NULL),
          ('MIN_AMOUNT', 100, NULL)) AS v(lt, amt, cnt)
CROSS JOIN (VALUES ('STANDARD'), ('PREMIER')) AS t(tier);

CREATE TABLE network.external_accounts (
  bank_code varchar(11) NOT NULL,
  account_number_hmac varchar(64) NOT NULL,
  account_number_enc text NOT NULL,
  holder_name varchar(120) NOT NULL,
  status varchar(10) NOT NULL DEFAULT 'ACTIVE',
  is_mule boolean NOT NULL DEFAULT false,
  PRIMARY KEY (bank_code, account_number_hmac)
);

CREATE TABLE network.network_payments (
  id uuid PRIMARY KEY,
  network_ref varchar(64) NOT NULL UNIQUE,
  originator_ref varchar(64) NOT NULL UNIQUE,
  amount_minor bigint NOT NULL CHECK (amount_minor > 0),
  bank_code varchar(11) NOT NULL,
  account_number_hmac varchar(64) NOT NULL,
  status varchar(10) NOT NULL CHECK (status IN ('RECEIVED','SETTLED','REJECTED')),
  planned_outcome varchar(10) NOT NULL,
  settle_at timestamptz NOT NULL,
  callback_url text NOT NULL,
  callback_attempts integer NOT NULL DEFAULT 0,
  callback_delivered_at timestamptz,
  reject_reason varchar(60),
  received_at timestamptz NOT NULL,
  settled_at timestamptz
);
CREATE INDEX ix_network_due ON network.network_payments(settle_at) WHERE status = 'RECEIVED';

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA payments TO pbip_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA network TO pbip_app;
REVOKE UPDATE, DELETE, TRUNCATE ON payments.journals, payments.journal_entries FROM pbip_app;
REVOKE UPDATE, DELETE, TRUNCATE ON payments.transfer_events FROM pbip_app;
"""

DOWNGRADE = r"""
DROP TABLE IF EXISTS network.network_payments;
DROP TABLE IF EXISTS network.external_accounts;
DROP TABLE IF EXISTS payments.limit_policies;
DROP TABLE IF EXISTS payments.auth_challenges;
DROP TABLE IF EXISTS payments.transfer_events;
DROP TABLE IF EXISTS payments.transfers;
DROP TABLE IF EXISTS payments.payees;
"""


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    _script(UPGRADE)


def downgrade() -> None:
    _script(DOWNGRADE)
