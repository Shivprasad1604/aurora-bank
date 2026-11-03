"""Index the mock network's pending-callback poll.

`deliver_callbacks` runs every few seconds and filtered on columns no index covered, so each
poll scanned every network payment ever made (20k+ rows after seeding) and kept Postgres busy
while idle. The partial index holds only payments whose callback is still owed, so it is tiny.

Revision ID: 0004
Revises: 0003
"""

from alembic import op
from sqlalchemy.util import await_only

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE INDEX ix_network_callbacks_pending ON network.network_payments (received_at)
  WHERE callback_delivered_at IS NULL AND status IN ('SETTLED', 'REJECTED');
"""

DOWNGRADE = r"""
DROP INDEX IF EXISTS network.ix_network_callbacks_pending;
"""


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    _script(UPGRADE)


def downgrade() -> None:
    _script(DOWNGRADE)
