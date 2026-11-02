"""Audit writer (single appender of the hash chain), search and verification."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pbip_common.auth import Principal, Role

from payments_core.domain.audit.chain import GENESIS, ChainVerification, compute_hash
from payments_core.domain.audit.ports import AuditRepository
from payments_core.domain.shared.tx import Tx, UnitOfWork

__all__ = ["AuditService", "ChainVerification"]

READ_ROLES = (Role.COMPLIANCE_OFFICER, Role.FRAUD_SUPERVISOR)


class AuditService:
    def __init__(self, uow: UnitOfWork) -> None:
        self._uow = uow

    @staticmethod
    def _repo(tx: Tx) -> AuditRepository:
        repo: AuditRepository = tx.repo("audit_log")
        return repo

    async def append(self, tx: Tx, event: dict[str, Any]) -> int:
        """Append one event. Runs in the consumer's transaction with `processed_events`."""
        repo = self._repo(tx)
        await repo.lock_chain()
        last = await repo.last()
        seq, prev = (last[0] + 1, last[1]) if last else (1, GENESIS)
        row = {
            "seq": seq,
            "id": str(event["id"]),
            "occurred_at": datetime.fromisoformat(event["occurred_at"]),
            "actor_type": event["actor_type"],
            "actor_id": event.get("actor_id"),
            "action": event["action"],
            "entity_type": event["entity_type"],
            "entity_id": event.get("entity_id"),
            "before": event.get("before"),
            "after": event.get("after"),
            "reason": event.get("reason"),
            "ip": event.get("ip"),
            "user_agent": event.get("user_agent"),
            "device_id": event.get("device_id"),
            "trace_id": event.get("trace_id"),
            "prev_hash": prev,
        }
        row["hash"] = compute_hash(prev, _hashable(row))
        await repo.insert(row)
        return seq

    async def verify(self, principal: Principal | None = None) -> ChainVerification:
        if principal is not None:
            principal.require(*READ_ROLES)
        prev = GENESIS
        n = 0
        async with self._uow() as tx:
            async for row in self._repo(tx).iterate():
                n += 1
                if row["prev_hash"] != prev or compute_hash(prev, _hashable(row)) != row["hash"]:
                    return ChainVerification(False, n, int(row["seq"]))
                prev = row["hash"]
        return ChainVerification(True, n)

    async def search(
        self,
        principal: Principal,
        entity_type: str | None,
        entity_id: str | None,
        actor_id: str | None,
        limit: int,
        before_seq: int | None,
    ) -> list[dict[str, Any]]:
        principal.require(*READ_ROLES)
        async with self._uow() as tx:
            return await self._repo(tx).search(entity_type, entity_id, actor_id, limit, before_seq)


def _hashable(row: dict[str, Any]) -> dict[str, Any]:
    """Normalise DB/wire types so a row hashes identically on write and on verification."""
    out = dict(row)
    occurred = out["occurred_at"]
    out["occurred_at"] = occurred.isoformat() if isinstance(occurred, datetime) else str(occurred)
    out["id"] = str(out["id"])
    out["ip"] = str(out["ip"]) if out.get("ip") is not None else None
    return out
