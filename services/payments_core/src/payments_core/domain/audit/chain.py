"""Hash-chained audit log: hash = SHA-256(prev_hash || canonical_json(row))."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

GENESIS = "0" * 64
CHAINED_FIELDS = (
    "seq",
    "id",
    "occurred_at",
    "actor_type",
    "actor_id",
    "action",
    "entity_type",
    "entity_id",
    "before",
    "after",
    "reason",
    "ip",
    "user_agent",
    "device_id",
    "trace_id",
)


def canonical_json(row: Mapping[str, Any]) -> str:
    """Deterministic JSON of the chained fields (sorted keys, no whitespace, str fallbacks)."""
    subset = {k: row.get(k) for k in CHAINED_FIELDS}
    return json.dumps(
        subset, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False
    )


def compute_hash(prev_hash: str, row: Mapping[str, Any]) -> str:
    return hashlib.sha256((prev_hash + canonical_json(row)).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class ChainVerification:
    valid: bool
    checked: int
    first_broken_seq: int | None = None


def verify_chain(rows: Iterable[Mapping[str, Any]], start_prev: str = GENESIS) -> ChainVerification:
    """Rows must be ordered by seq. Detects edits, deletions (prev mismatch) and reordering."""
    prev = start_prev
    n = 0
    for row in rows:
        n += 1
        if row["prev_hash"] != prev or compute_hash(prev, row) != row["hash"]:
            return ChainVerification(False, n, int(row["seq"]))
        prev = str(row["hash"])
    return ChainVerification(True, n)
