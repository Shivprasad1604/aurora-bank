"""intel schema: consent, clickstream, facts, profiles, segments, products, recommendations,
loans, risk profiles + dashboard views.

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
CREATE TABLE intel.customer_attributes (
  customer_id uuid PRIMARY KEY,
  subject_id varchar(64) NOT NULL UNIQUE,
  auth_sub varchar(64) NOT NULL UNIQUE,
  age integer NOT NULL, age_band varchar(10) NOT NULL, income_band varchar(20) NOT NULL,
  employment_type varchar(30) NOT NULL, city_tier integer NOT NULL,
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE intel.consents (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  purpose varchar(20) NOT NULL CHECK (purpose IN ('ANALYTICS','PERSONALISATION','ASSISTANT_HISTORY')),
  granted boolean NOT NULL,
  notice_version varchar(20) NOT NULL,
  granted_at timestamptz NOT NULL,
  withdrawn_at timestamptz
);
CREATE INDEX ix_consents_customer ON intel.consents(customer_id, purpose, granted_at DESC);

CREATE TABLE intel.clickstream_events (
  event_id uuid PRIMARY KEY,
  subject_id varchar(64) NOT NULL,
  session_id varchar(64) NOT NULL,
  event_name varchar(30) NOT NULL,
  page varchar(128), element_id varchar(64), product_id varchar(64), recommendation_id varchar(64),
  properties jsonb NOT NULL DEFAULT '{}'::jsonb,
  device_type varchar(10), truncated_ip varchar(45),
  occurred_at timestamptz NOT NULL,
  received_at timestamptz NOT NULL
);
CREATE INDEX ix_click_subject_time ON intel.clickstream_events(subject_id, occurred_at);
CREATE INDEX ix_click_time ON intel.clickstream_events(occurred_at);

CREATE TABLE intel.txn_facts (
  txn_id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  subject_id varchar(64) NOT NULL,
  account_id uuid,
  direction varchar(2) NOT NULL,
  amount_minor bigint NOT NULL,
  balance_after_minor bigint,
  category varchar(30) NOT NULL,
  merchant varchar(120),
  channel varchar(20) NOT NULL,
  occurred_at timestamptz NOT NULL
);
CREATE INDEX ix_txn_customer_time ON intel.txn_facts(customer_id, occurred_at);

CREATE TABLE intel.transfer_facts (
  transfer_id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  initiated_at timestamptz NOT NULL,
  max_stage integer NOT NULL DEFAULT 1,
  final_status varchar(16)
);

CREATE TABLE intel.segments (
  code varchar(40) PRIMARY KEY,
  name varchar(80) NOT NULL, description varchar(300) NOT NULL,
  centroid jsonb NOT NULL, size integer NOT NULL, model_version varchar(40) NOT NULL,
  computed_at timestamptz NOT NULL
);

CREATE TABLE intel.behaviour_profiles (
  customer_id uuid PRIMARY KEY,
  subject_id varchar(64) NOT NULL,
  computed_at timestamptz NOT NULL,
  monthly_income_minor bigint NOT NULL, income_regularity double precision NOT NULL,
  monthly_spend_minor bigint NOT NULL, savings_rate double precision NOT NULL,
  spend_by_category jsonb NOT NULL, balance_trend double precision NOT NULL,
  idle_balance_minor bigint NOT NULL, engagement_score double precision NOT NULL,
  product_interest jsonb NOT NULL, segment_code varchar(40),
  health_score integer NOT NULL, health_factors jsonb NOT NULL,
  extras jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE intel.products (
  id varchar(20) PRIMARY KEY,
  family varchar(12) NOT NULL, subtype varchar(30) NOT NULL, name varchar(80) NOT NULL,
  description varchar(300) NOT NULL, risk_level integer NOT NULL CHECK (risk_level BETWEEN 1 AND 5),
  rate_bps integer NOT NULL, min_amount_minor bigint NOT NULL, max_amount_minor bigint NOT NULL,
  min_tenure_months integer NOT NULL, max_tenure_months integer NOT NULL,
  lock_in_months integer NOT NULL, tax_benefit boolean NOT NULL, eligibility jsonb NOT NULL,
  status varchar(10) NOT NULL DEFAULT 'ACTIVE'
);

CREATE TABLE intel.customer_products (
  customer_id uuid NOT NULL, product_id varchar(20) NOT NULL REFERENCES intel.products(id),
  opened_at timestamptz NOT NULL, status varchar(10) NOT NULL,
  PRIMARY KEY (customer_id, product_id)
);

CREATE TABLE intel.risk_profiles (
  id uuid PRIMARY KEY, customer_id uuid NOT NULL, answers jsonb NOT NULL,
  score integer NOT NULL CHECK (score BETWEEN 8 AND 40), category varchar(30) NOT NULL,
  valid_until timestamptz NOT NULL, created_at timestamptz NOT NULL
);
CREATE INDEX ix_risk_profiles ON intel.risk_profiles(customer_id, created_at DESC);

CREATE TABLE intel.recommendations (
  id uuid PRIMARY KEY, customer_id uuid NOT NULL, product_id varchar(20) NOT NULL,
  rank integer NOT NULL, score double precision NOT NULL, reasons jsonb NOT NULL,
  personalised boolean NOT NULL, generated_at timestamptz NOT NULL, expires_at timestamptz NOT NULL
);
CREATE INDEX ix_recos_customer ON intel.recommendations(customer_id, generated_at DESC);

CREATE TABLE intel.recommendation_feedback (
  id uuid PRIMARY KEY, recommendation_id uuid NOT NULL, customer_id uuid NOT NULL,
  product_id varchar(20) NOT NULL,
  type varchar(12) NOT NULL CHECK (type IN ('IMPRESSION','CLICK','DISMISS','APPLY')),
  reason varchar(200), occurred_at timestamptz NOT NULL
);
CREATE INDEX ix_feedback_time ON intel.recommendation_feedback(occurred_at);

CREATE TABLE intel.loan_applications (
  id uuid PRIMARY KEY, customer_id uuid NOT NULL, product_id varchar(20) NOT NULL,
  amount_minor bigint NOT NULL CHECK (amount_minor > 0), tenure_months integer NOT NULL,
  rate_bps integer NOT NULL, emi_minor bigint NOT NULL, foir_bps integer NOT NULL,
  eligibility jsonb NOT NULL, status varchar(12) NOT NULL, submitted_at timestamptz NOT NULL
);

CREATE TABLE intel.customer_flags (
  customer_id uuid PRIMARY KEY, open_fraud_case boolean NOT NULL DEFAULT false,
  updated_at timestamptz NOT NULL
);

CREATE TABLE intel.outbox (
  id uuid PRIMARY KEY, stream varchar(100) NOT NULL, event_type varchar(100) NOT NULL,
  payload jsonb NOT NULL, headers jsonb NOT NULL DEFAULT '{}'::jsonb,
  created_at timestamptz NOT NULL, published_at timestamptz, attempts integer NOT NULL DEFAULT 0
);
CREATE INDEX ix_intel_outbox ON intel.outbox(created_at, id) WHERE published_at IS NULL;

CREATE TABLE intel.processed_events (
  event_id uuid NOT NULL, consumer varchar(100) NOT NULL, processed_at timestamptz NOT NULL,
  PRIMARY KEY (event_id, consumer)
);

-- Dashboard views (SPEC 10.6). Numbers are asserted against SQL reference queries (UC11-AC4).
CREATE VIEW intel.v_daily_engagement AS
SELECT date_trunc('day', occurred_at AT TIME ZONE 'Asia/Kolkata')::date AS day,
       count(DISTINCT subject_id) AS active_users,
       count(DISTINCT session_id) AS sessions,
       count(*) FILTER (WHERE event_name = 'page_view') AS page_views
FROM intel.clickstream_events GROUP BY 1;

CREATE VIEW intel.v_transfer_funnel AS
SELECT count(*) AS initiated,
       count(*) FILTER (WHERE max_stage >= 2) AS authorised,
       count(*) FILTER (WHERE final_status = 'COMPLETED') AS completed,
       count(*) FILTER (WHERE final_status IN ('CANCELLED','BLOCKED','REVERSED')) AS dropped
FROM intel.transfer_facts;

CREATE VIEW intel.v_spend_by_segment_category_month AS
SELECT coalesce(p.segment_code, 'UNSEGMENTED') AS segment_code, f.category,
       date_trunc('month', f.occurred_at AT TIME ZONE 'Asia/Kolkata')::date AS month,
       sum(f.amount_minor)::bigint AS spend_minor, count(DISTINCT f.customer_id) AS customers
FROM intel.txn_facts f LEFT JOIN intel.behaviour_profiles p USING (customer_id)
WHERE f.direction = 'DR' AND f.category NOT IN ('Transfers','Investments')
GROUP BY 1, 2, 3;

CREATE VIEW intel.v_product_affinity AS
WITH seg AS (SELECT segment_code, count(*) AS n FROM intel.behaviour_profiles GROUP BY 1),
     tot AS (SELECT count(*) AS n FROM intel.behaviour_profiles),
     held AS (SELECT p.segment_code, cp.product_id, count(*) AS n
              FROM intel.customer_products cp JOIN intel.behaviour_profiles p USING (customer_id)
              GROUP BY 1, 2),
     overall AS (SELECT product_id, count(*) AS n FROM intel.customer_products GROUP BY 1)
SELECT held.segment_code, held.product_id,
       held.n::double precision / seg.n AS adoption_rate,
       (held.n::double precision / seg.n) / nullif(overall.n::double precision / tot.n, 0) AS lift
FROM held JOIN seg USING (segment_code) JOIN overall USING (product_id) CROSS JOIN tot;

CREATE VIEW intel.v_reco_performance_daily AS
SELECT date_trunc('day', occurred_at AT TIME ZONE 'Asia/Kolkata')::date AS day,
       count(*) FILTER (WHERE type = 'IMPRESSION') AS impressions,
       count(*) FILTER (WHERE type = 'CLICK') AS clicks,
       count(*) FILTER (WHERE type = 'DISMISS') AS dismissals,
       count(*) FILTER (WHERE type = 'APPLY') AS applications
FROM intel.recommendation_feedback GROUP BY 1;

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA intel TO pbip_app;
"""

DOWNGRADE = r"""
DROP VIEW IF EXISTS intel.v_reco_performance_daily, intel.v_product_affinity,
  intel.v_spend_by_segment_category_month, intel.v_transfer_funnel, intel.v_daily_engagement;
DROP TABLE IF EXISTS intel.processed_events, intel.outbox, intel.customer_flags,
  intel.loan_applications, intel.recommendation_feedback, intel.recommendations,
  intel.risk_profiles, intel.customer_products, intel.products, intel.behaviour_profiles,
  intel.segments, intel.transfer_facts, intel.txn_facts, intel.clickstream_events,
  intel.consents, intel.customer_attributes;
"""


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    _script(UPGRADE)


def downgrade() -> None:
    _script(DOWNGRADE)
