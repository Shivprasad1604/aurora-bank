"""Ledger, accounts, customers, outbox, idempotency, notifications, reconciliation, audit.

Revision ID: 0001
Revises:
"""

from alembic import op
from sqlalchemy.util import await_only

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE payments.customers_ref (
  customer_id uuid PRIMARY KEY,
  keycloak_sub varchar(64) NOT NULL UNIQUE,
  display_name varchar(120) NOT NULL,
  tier varchar(20) NOT NULL DEFAULT 'STANDARD',
  outgoing_frozen boolean NOT NULL DEFAULT false,
  frozen_reason varchar(200),
  frozen_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  version integer NOT NULL DEFAULT 0
);

CREATE TABLE payments.customer_profile (
  customer_id uuid PRIMARY KEY REFERENCES payments.customers_ref(customer_id),
  dob date, age_band varchar(10), city varchar(60), city_tier integer,
  employment_type varchar(30), income_band varchar(20),
  email_enc text, phone_enc text, email_hmac varchar(64), phone_hmac varchar(64),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE payments.accounts (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL REFERENCES payments.customers_ref(customer_id),
  account_number_enc text NOT NULL,
  account_number_hmac varchar(64) NOT NULL UNIQUE,
  last4 varchar(4) NOT NULL,
  type varchar(10) NOT NULL CHECK (type IN ('SAVINGS','CURRENT','SALARY')),
  currency char(3) NOT NULL DEFAULT 'INR',
  status varchar(12) NOT NULL DEFAULT 'ACTIVE',
  opened_at timestamptz NOT NULL,
  nickname varchar(40),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  version integer NOT NULL DEFAULT 0
);
CREATE INDEX ix_accounts_customer ON payments.accounts(customer_id);

CREATE TABLE payments.ledger_accounts (
  id uuid PRIMARY KEY,
  kind varchar(10) NOT NULL CHECK (kind IN ('CUSTOMER','SYSTEM')),
  account_id uuid UNIQUE REFERENCES payments.accounts(id),
  system_code varchar(30) UNIQUE,
  currency char(3) NOT NULL DEFAULT 'INR',
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((kind = 'CUSTOMER' AND account_id IS NOT NULL AND system_code IS NULL)
      OR (kind = 'SYSTEM' AND account_id IS NULL AND system_code IS NOT NULL))
);

CREATE TABLE payments.balances (
  ledger_account_id uuid PRIMARY KEY REFERENCES payments.ledger_accounts(id),
  ledger_minor bigint NOT NULL DEFAULT 0,
  available_minor bigint NOT NULL DEFAULT 0,
  allow_negative boolean NOT NULL DEFAULT false,
  version integer NOT NULL DEFAULT 0,
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ck_balance_non_negative CHECK (allow_negative OR (ledger_minor >= 0 AND available_minor >= 0)),
  CONSTRAINT ck_available_le_ledger CHECK (allow_negative OR available_minor <= ledger_minor)
);

CREATE TABLE payments.journals (
  id uuid PRIMARY KEY,
  type varchar(15) NOT NULL CHECK (type IN ('TRANSFER','FEE','REVERSAL','REIMBURSEMENT','SEED')),
  transfer_id uuid,
  narrative varchar(200) NOT NULL,
  channel varchar(20) NOT NULL,
  merchant varchar(120),
  merchant_code varchar(8),
  category varchar(30) NOT NULL,
  currency char(3) NOT NULL,
  posted_at timestamptz NOT NULL,
  created_by varchar(64) NOT NULL
);
CREATE INDEX ix_journals_transfer ON payments.journals(transfer_id) WHERE transfer_id IS NOT NULL;

CREATE TABLE payments.journal_entries (
  id uuid PRIMARY KEY,
  journal_id uuid NOT NULL REFERENCES payments.journals(id),
  ledger_account_id uuid NOT NULL REFERENCES payments.ledger_accounts(id),
  direction varchar(2) NOT NULL CHECK (direction IN ('DR','CR')),
  amount_minor bigint NOT NULL CHECK (amount_minor > 0),
  balance_after_minor bigint NOT NULL,
  posted_at timestamptz NOT NULL
);
CREATE INDEX ix_entries_journal ON payments.journal_entries(journal_id);
CREATE INDEX ix_entries_account_time ON payments.journal_entries(ledger_account_id, posted_at DESC, id DESC);

-- Σ DR = Σ CR per journal, checked at COMMIT (deferred) so entries can be inserted one by one.
CREATE FUNCTION payments.check_journal_balanced() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE d bigint; c bigint;
BEGIN
  SELECT COALESCE(SUM(amount_minor) FILTER (WHERE direction = 'DR'), 0),
         COALESCE(SUM(amount_minor) FILTER (WHERE direction = 'CR'), 0)
    INTO d, c FROM payments.journal_entries WHERE journal_id = NEW.journal_id;
  IF d <> c OR d = 0 THEN
    RAISE EXCEPTION 'journal % is unbalanced (DR %, CR %)', NEW.journal_id, d, c
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER trg_journal_balanced AFTER INSERT ON payments.journal_entries
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION payments.check_journal_balanced();

CREATE TABLE payments.holds (
  id uuid PRIMARY KEY,
  ledger_account_id uuid NOT NULL REFERENCES payments.ledger_accounts(id),
  transfer_id uuid,
  amount_minor bigint NOT NULL CHECK (amount_minor > 0),
  status varchar(10) NOT NULL CHECK (status IN ('ACTIVE','RELEASED','CAPTURED','EXPIRED')),
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_holds_active ON payments.holds(expires_at) WHERE status = 'ACTIVE';
CREATE INDEX ix_holds_transfer ON payments.holds(transfer_id);

CREATE TABLE payments.idempotency_records (
  customer_id uuid NOT NULL,
  key varchar(128) NOT NULL,
  request_hash varchar(64) NOT NULL,
  response_status integer,
  response_body jsonb,
  expires_at timestamptz NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (customer_id, key)
);

CREATE TABLE payments.notifications (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  type varchar(40) NOT NULL,
  title varchar(120) NOT NULL,
  body text NOT NULL,
  channel varchar(10) NOT NULL DEFAULT 'IN_APP',
  read_at timestamptz,
  related_entity varchar(80),
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ix_notifications_customer ON payments.notifications(customer_id, created_at DESC);

CREATE TABLE payments.outbox (
  id uuid PRIMARY KEY,
  stream varchar(100) NOT NULL,
  event_type varchar(100) NOT NULL,
  payload jsonb NOT NULL,
  headers jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL,
  published_at timestamptz,
  attempts integer NOT NULL DEFAULT 0
);
CREATE INDEX ix_outbox_unpublished ON payments.outbox(created_at, id) WHERE published_at IS NULL;

CREATE TABLE payments.processed_events (
  event_id uuid NOT NULL,
  consumer varchar(100) NOT NULL,
  processed_at timestamptz NOT NULL,
  PRIMARY KEY (event_id, consumer)
);

CREATE TABLE payments.reconciliation_runs (
  id uuid PRIMARY KEY,
  run_at timestamptz NOT NULL,
  journals_checked integer NOT NULL,
  breaks_found integer NOT NULL,
  details jsonb NOT NULL
);

CREATE TABLE audit.audit_events (
  seq bigint PRIMARY KEY,
  id uuid NOT NULL UNIQUE,
  occurred_at timestamptz NOT NULL,
  actor_type varchar(12) NOT NULL,
  actor_id varchar(64),
  action varchar(80) NOT NULL,
  entity_type varchar(40) NOT NULL,
  entity_id varchar(64),
  before jsonb,
  after jsonb,
  reason varchar(500),
  ip inet,
  user_agent varchar(300),
  device_id varchar(80),
  trace_id varchar(64),
  prev_hash char(64) NOT NULL,
  hash char(64) NOT NULL
);
CREATE INDEX ix_audit_entity ON audit.audit_events(entity_type, entity_id, seq);
CREATE INDEX ix_audit_actor ON audit.audit_events(actor_id, seq);

-- System ledger accounts (contra accounts; may run negative).
INSERT INTO payments.ledger_accounts (id, kind, system_code, currency)
SELECT gen_random_uuid(), 'SYSTEM', code, 'INR'
FROM unnest(ARRAY['NETWORK_CLEARING','SUSPENSE','FEES_INCOME','GST_PAYABLE','FRAUD_WRITE_OFF',
                  'SEED_FUNDING']) AS code;
INSERT INTO payments.balances (ledger_account_id, ledger_minor, available_minor, allow_negative)
SELECT id, 0, 0, true FROM payments.ledger_accounts WHERE kind = 'SYSTEM';

-- Runtime role: insert-only on the ledger history and the audit log.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA payments TO pbip_app;
GRANT SELECT, INSERT ON ALL TABLES IN SCHEMA audit TO pbip_app;
REVOKE UPDATE, DELETE, TRUNCATE ON payments.journals, payments.journal_entries FROM pbip_app;
REVOKE UPDATE, DELETE, TRUNCATE ON audit.audit_events FROM pbip_app;
"""

DOWNGRADE = r"""
DROP TABLE IF EXISTS audit.audit_events;
DROP TABLE IF EXISTS payments.reconciliation_runs;
DROP TABLE IF EXISTS payments.processed_events;
DROP TABLE IF EXISTS payments.outbox;
DROP TABLE IF EXISTS payments.notifications;
DROP TABLE IF EXISTS payments.idempotency_records;
DROP TABLE IF EXISTS payments.holds;
DROP TRIGGER IF EXISTS trg_journal_balanced ON payments.journal_entries;
DROP FUNCTION IF EXISTS payments.check_journal_balanced();
DROP TABLE IF EXISTS payments.journal_entries;
DROP TABLE IF EXISTS payments.journals;
DROP TABLE IF EXISTS payments.balances;
DROP TABLE IF EXISTS payments.ledger_accounts;
DROP TABLE IF EXISTS payments.accounts;
DROP TABLE IF EXISTS payments.customer_profile;
DROP TABLE IF EXISTS payments.customers_ref;
"""


def _script(sql: str) -> None:
    # asyncpg prepares statements, which rejects multi-statement scripts; the raw driver
    # connection uses the simple query protocol instead (still inside Alembic's transaction).
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    _script(UPGRADE)


def downgrade() -> None:
    _script(DOWNGRADE)
