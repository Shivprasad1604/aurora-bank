"""assistant schema: conversations, messages, feedback, KB chunks (pgvector), eval runs.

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
CREATE TABLE assistant.conversations (
  id uuid PRIMARY KEY,
  customer_id uuid NOT NULL,
  started_at timestamptz NOT NULL,
  last_message_at timestamptz NOT NULL,
  retained_until timestamptz NOT NULL,
  title varchar(80) NOT NULL,
  turns integer NOT NULL DEFAULT 0,
  deleted_at timestamptz
);
CREATE INDEX ix_conv_customer ON assistant.conversations(customer_id, last_message_at DESC);
CREATE INDEX ix_conv_retention ON assistant.conversations(retained_until);

CREATE TABLE assistant.messages (
  id uuid PRIMARY KEY,
  conversation_id uuid NOT NULL REFERENCES assistant.conversations(id) ON DELETE CASCADE,
  role varchar(10) NOT NULL CHECK (role IN ('user', 'assistant')),
  -- Redacted text; NULL when the customer has not consented to ASSISTANT_HISTORY
  -- (turn metadata is still kept for quality and safety monitoring, UC08-AC6).
  content_redacted text,
  tool_calls jsonb NOT NULL DEFAULT '[]'::jsonb,
  latency_ms integer,
  tokens_in integer NOT NULL DEFAULT 0,
  tokens_out integer NOT NULL DEFAULT 0,
  model varchar(60),
  guardrail_flags jsonb NOT NULL DEFAULT '{}'::jsonb,
  citations jsonb NOT NULL DEFAULT '[]'::jsonb,
  category varchar(30),
  created_at timestamptz NOT NULL
);
CREATE INDEX ix_msg_conv ON assistant.messages(conversation_id, created_at);
CREATE INDEX ix_msg_time ON assistant.messages(created_at);

CREATE TABLE assistant.feedback (
  message_id uuid PRIMARY KEY REFERENCES assistant.messages(id) ON DELETE CASCADE,
  rating varchar(4) NOT NULL CHECK (rating IN ('UP', 'DOWN')),
  comment varchar(500),
  created_at timestamptz NOT NULL
);

CREATE TABLE assistant.kb_chunks (
  id uuid PRIMARY KEY,
  doc_slug varchar(80) NOT NULL,
  title varchar(200) NOT NULL,
  chunk_index integer NOT NULL,
  content text NOT NULL,
  embedding vector(384) NOT NULL,
  embedder varchar(60) NOT NULL,
  UNIQUE (doc_slug, chunk_index)
);

CREATE TABLE assistant.eval_runs (
  id uuid PRIMARY KEY,
  run_at timestamptz NOT NULL,
  provider varchar(40) NOT NULL,
  model varchar(60) NOT NULL,
  suite varchar(20) NOT NULL,
  metrics jsonb NOT NULL,
  passed boolean NOT NULL
);

GRANT USAGE ON SCHEMA assistant TO pbip_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA assistant TO pbip_app;
"""

DOWNGRADE = r"""
DROP TABLE IF EXISTS assistant.eval_runs, assistant.kb_chunks, assistant.feedback,
  assistant.messages, assistant.conversations;
"""


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    _script(UPGRADE)


def downgrade() -> None:
    _script(DOWNGRADE)
