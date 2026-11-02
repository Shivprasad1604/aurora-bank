"""Ruleset v2: v1 + R012 (new device and meaningful amount) — ADR 0008.

Revision ID: 0003
Revises: 0002
"""

import json

from alembic import op
from sqlalchemy.util import await_only

from risk_engine.domain.rules import ADDITIONAL_RULES

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _script(sql: str) -> None:
    raw = op.get_bind().connection.driver_connection
    await_only(raw.execute(sql))


def upgrade() -> None:
    r = ADDITIONAL_RULES[0]
    cond = json.dumps(r["condition"]).replace("'", "''")
    _script(f"""
        INSERT INTO risk.rules (id, rule_key, version, name, condition, score_weight,
            is_hard_floor, status, maker_id, checker_id, activated_at)
        VALUES (gen_random_uuid(), '{r["rule_key"]}', 1, '{r["name"]}', '{cond}'::jsonb,
            {r["score_weight"]}, false, 'ACTIVE', 'seed', 'seed', now());
        UPDATE risk.rulesets SET active = false WHERE active;
        INSERT INTO risk.rulesets (version, rule_ids, activated_at, activated_by, previous_version,
            active)
        SELECT 2, (SELECT rule_ids FROM risk.rulesets WHERE version = 1)
               || (SELECT id FROM risk.rules WHERE rule_key = '{r["rule_key"]}' AND version = 1),
               now(), 'seed', 1, true;
    """)


def downgrade() -> None:
    _script("""
        DELETE FROM risk.rulesets WHERE version = 2;
        UPDATE risk.rulesets SET active = (version = 1);
        DELETE FROM risk.rules WHERE rule_key = 'R012' AND version = 1;
    """)
