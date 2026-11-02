"""Audit log (staff, read-only) and internal reconciliation routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from pbip_common.pagination import decode_cursor, encode_cursor

from payments_core.api.deps import ContainerDep, PrincipalDep
from payments_core.api.schemas import AuditEventOut, AuditPageOut, ChainOut, ReconciliationOut

router = APIRouter(tags=["audit"])


@router.get("/v1/ops/audit", response_model=AuditPageOut, operation_id="searchAudit")
async def search_audit(
    c: ContainerDep,
    principal: PrincipalDep,
    entity_type: Annotated[str | None, Query(max_length=40)] = None,
    entity_id: Annotated[str | None, Query(max_length=64)] = None,
    actor_id: Annotated[str | None, Query(max_length=64)] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditPageOut:
    before = (decode_cursor(cursor) or {}).get("seq")
    rows = await c.audit.search(
        principal, entity_type, entity_id, actor_id, limit + 1, int(before) if before else None
    )
    nxt = encode_cursor({"seq": rows[limit - 1]["seq"]}) if len(rows) > limit else None
    return AuditPageOut(
        items=[AuditEventOut.model_validate(r) for r in rows[:limit]], next_cursor=nxt
    )


@router.post("/v1/ops/audit/verify", response_model=ChainOut, operation_id="verifyAuditChain")
async def verify_audit(c: ContainerDep, principal: PrincipalDep) -> ChainOut:
    v = await c.audit.verify(principal)
    return ChainOut(valid=v.valid, checked=v.checked, first_broken_seq=v.first_broken_seq)


@router.post(
    "/v1/internal/reconciliation/run",
    response_model=ReconciliationOut,
    operation_id="runReconciliation",
    tags=["internal"],
)
async def run_reconciliation(c: ContainerDep, principal: PrincipalDep) -> ReconciliationOut:
    r = await c.reconciliation.run(principal)
    return ReconciliationOut(
        id=r.id,
        run_at=r.run_at,
        journals_checked=r.report.journals_checked,
        breaks_found=r.report.breaks,
        details=r.report.details(),
    )
