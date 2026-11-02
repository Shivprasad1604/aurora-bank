"""Maker-checker approval requests for rules, rulesets and model promotions.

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
CREATE TABLE risk.approval_requests (
  id uuid PRIMARY KEY,
  kind varchar(20) NOT NULL CHECK (kind IN ('RULE_ACTIVATE','RULE_RETIRE','RULESET_ROLLBACK',
                                            'MODEL_PROMOTE')),
  subject_id varchar(64) NOT NULL,
  summary varchar(300) NOT NULL,
  payload jsonb NOT NULL DEFAULT '{}'::jsonb,
  maker_id varchar(64) NOT NULL,
  status varchar(10) NOT NULL CHECK (status IN ('PENDING','APPROVED','REJECTED')),
  checker_id varchar(64),
  decision_reason varchar(500),
  created_at timestamptz NOT NULL,
  decided_at timestamptz
);
CREATE INDEX ix_approvals_pending ON risk.approval_requests(created_at) WHERE status = 'PENDING';
-- At most one pending request per subject and kind.
CREATE UNIQUE INDEX ux_approvals_open ON risk.approval_requests(kind, subject_id)
  WHERE status = 'PENDING';
GRANT SELECT, INSERT, UPDATE ON risk.approval_requests TO pbip_app;
"""


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    _script(UPGRADE)


def downgrade() -> None:
    _script("DROP TABLE IF EXISTS risk.approval_requests;")
