"""Customer alerts/security and staff fraud-operations routes."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from payments_core.api.deps import ContainerDep, IdempotencyKeyDep, PrincipalDep, actor_of

router = APIRouter(tags=["alerts", "ops"])


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RespondIn(Strict):
    response: Literal["CONFIRMED", "NOT_ME"]


class AssignIn(Strict):
    assignee_id: str | None = Field(default=None, max_length=64)


class NoteIn(Strict):
    text: str = Field(min_length=1, max_length=2000)


class ActionIn(Strict):
    action: Literal[
        "RELEASE_PAYMENT", "REJECT_PAYMENT", "BLOCK_PAYEE", "FREEZE", "UNFREEZE", "REIMBURSE"
    ]
    params: dict[str, Any] = Field(default_factory=dict)


class CloseIn(Strict):
    outcome: Literal["GENUINE", "FRAUD_ATO", "SCAM_APP"]
    notes: str = Field(default="", max_length=2000)


class RevealIn(Strict):
    reason: str = Field(min_length=10, max_length=500)


# ---------------------------------------------------------------- customer
@router.get("/v1/alerts", operation_id="listAlerts")
async def list_alerts(c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    return {"items": await c.fraud_ops.customer_alerts(p)}


@router.post("/v1/alerts/{alert_id}/respond", operation_id="respondToAlert")
async def respond(
    alert_id: UUID, body: RespondIn, request: Request, c: ContainerDep, p: PrincipalDep
) -> dict[str, Any]:
    return await c.fraud_ops.respond(p, actor_of(p, request), alert_id, body.response)


@router.post("/v1/security/freeze", operation_id="freezeOutgoing")
async def freeze(request: Request, c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    return await c.fraud_ops.self_freeze(p, actor_of(p, request))


@router.get("/v1/security/events", operation_id="securityEvents")
async def security_events(c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    async with c.uow() as tx:
        customer = await c.accounts.resolve_customer(tx, p)
        notes = await c.notifications.list(tx, customer.customer_id, 50)
    kinds = {
        "SECURITY_ALERT",
        "ACCOUNT_FROZEN",
        "PAYEE_ADDED",
        "TRANSFER_BLOCKED",
        "TRANSFER_HELD",
        "REIMBURSED",
    }
    return {
        "outgoing_frozen": customer.outgoing_frozen,
        "items": [
            {
                "type": n["type"],
                "title": n["title"],
                "body": n["body"],
                "created_at": n["created_at"].isoformat(),
            }
            for n in notes
            if n["type"] in kinds
        ][:20],
    }


# ------------------------------------------------------------------- staff
@router.get("/v1/ops/fraud/overview", operation_id="fraudOverview")
async def overview(c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    return await c.fraud_ops.overview(p)


@router.get("/v1/ops/alerts", operation_id="alertQueue")
async def queue(
    c: ContainerDep,
    p: PrincipalDep,
    priority: Annotated[Literal["CRITICAL", "HIGH", "MEDIUM"] | None, Query()] = None,
    include_closed: bool = False,
) -> dict[str, Any]:
    return {"items": await c.fraud_ops.queue(p, priority, include_closed)}


@router.post("/v1/ops/alerts/{alert_id}/assign", operation_id="assignAlert")
async def assign(
    alert_id: UUID, c: ContainerDep, p: PrincipalDep, body: AssignIn | None = None
) -> dict[str, Any]:
    return await c.fraud_ops.assign(p, alert_id, body.assignee_id if body else None)


@router.get("/v1/ops/cases/{case_id}", operation_id="getCase")
async def case(case_id: UUID, c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    return await c.fraud_ops.case_view(p, case_id)


@router.post("/v1/ops/cases/{case_id}/notes", status_code=204, operation_id="addCaseNote")
async def note(case_id: UUID, body: NoteIn, c: ContainerDep, p: PrincipalDep) -> None:
    await c.fraud_ops.note(p, case_id, body.text)


@router.post("/v1/ops/cases/{case_id}/actions", operation_id="caseAction")
async def action(
    case_id: UUID, body: ActionIn, c: ContainerDep, p: PrincipalDep, key: IdempotencyKeyDep
) -> dict[str, Any]:
    return await c.fraud_ops.action(p, case_id, body.action, body.params, key)


@router.post("/v1/ops/cases/{case_id}/close", operation_id="closeCase")
async def close(case_id: UUID, body: CloseIn, c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    return await c.fraud_ops.close(p, case_id, body.outcome, body.notes)


@router.post("/v1/ops/cases/{case_id}/reassign", operation_id="reassignCase")
async def reassign(
    case_id: UUID, body: AssignIn, c: ContainerDep, p: PrincipalDep
) -> dict[str, Any]:
    view = await c.fraud_ops.case_view(p, case_id)
    open_alerts = [a for a in view["alerts"] if a["status"] in ("NEW", "ASSIGNED", "IN_REVIEW")]
    out = [await c.fraud_ops.assign(p, UUID(a["id"]), body.assignee_id) for a in open_alerts]
    return {"case_id": str(case_id), "reassigned": len(out)}


@router.get("/v1/ops/approvals", operation_id="listApprovals")
async def approvals(
    c: ContainerDep,
    p: PrincipalDep,
    status: Literal["PENDING", "APPROVED", "REJECTED"] | None = "PENDING",
) -> dict[str, Any]:
    return {"items": await c.fraud_ops.approvals(p, status)}


@router.post("/v1/ops/approvals/{approval_id}/approve", operation_id="approve")
async def approve(approval_id: UUID, c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    return await c.fraud_ops.decide(p, approval_id, True)


@router.post("/v1/ops/approvals/{approval_id}/reject", operation_id="reject")
async def reject(approval_id: UUID, c: ContainerDep, p: PrincipalDep) -> dict[str, Any]:
    return await c.fraud_ops.decide(p, approval_id, False)


@router.post("/v1/ops/customers/{customer_id}/reveal", operation_id="revealCustomer")
async def reveal(
    customer_id: UUID, body: RevealIn, c: ContainerDep, p: PrincipalDep
) -> dict[str, Any]:
    return await c.fraud_ops.reveal(p, customer_id, body.reason)
