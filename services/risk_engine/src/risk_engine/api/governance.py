"""Rules, rulesets, approvals, models and drift endpoints."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pbip_common.auth import Role
from pydantic import BaseModel, ConfigDict, Field

from risk_engine.api.routes import C, P
from risk_engine.infrastructure.drift import run_drift

router = APIRouter(tags=["rules", "models"])


class RuleDraftIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule_key: str = Field(pattern=r"^R[0-9]{3}$")
    name: str = Field(min_length=3, max_length=80)
    description: str = Field(default="", max_length=500)
    condition: dict[str, Any]
    score_weight: int = Field(default=0, ge=0, le=1000)
    is_hard_floor: bool = False
    floor_band: Literal["STEP_UP", "HOLD", "BLOCK"] | None = None


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=500)


@router.get("/v1/rules", operation_id="listRules")
async def list_rules(c: C, p: P) -> dict[str, Any]:
    return await c.governance.list_rules(p)


@router.post("/v1/rules", status_code=201, operation_id="draftRule")
async def draft_rule(body: RuleDraftIn, c: C, p: P) -> dict[str, Any]:
    return await c.governance.draft(p, body.model_dump())


@router.post("/v1/rules/{rule_id}/backtest", operation_id="backtestRule")
async def backtest(rule_id: UUID, c: C, p: P) -> dict[str, Any]:
    return await c.governance.backtest(p, rule_id)


@router.post("/v1/rules/{rule_id}/submit", operation_id="submitRule")
async def submit(rule_id: UUID, c: C, p: P) -> dict[str, Any]:
    return await c.governance.submit(p, rule_id)


@router.post("/v1/rules/{rule_id}/retire", operation_id="requestRuleRetirement")
async def retire(rule_id: UUID, c: C, p: P) -> dict[str, Any]:
    return await c.governance.request_retire(p, rule_id)


@router.get("/v1/rulesets", operation_id="listRulesets")
async def rulesets(c: C, p: P) -> dict[str, Any]:
    return await c.governance.rulesets(p)


@router.post("/v1/rulesets/rollback", status_code=202, operation_id="requestRulesetRollback")
async def rollback(c: C, p: P) -> dict[str, Any]:
    return await c.governance.request_rollback(p)


@router.get("/v1/approvals", operation_id="listRiskApprovals")
async def approvals(
    c: C, p: P, status: Literal["PENDING", "APPROVED", "REJECTED"] | None = "PENDING"
) -> dict[str, Any]:
    return await c.governance.approvals(p, status)


@router.post("/v1/approvals/{approval_id}/approve", operation_id="approveRiskRequest")
async def approve(approval_id: UUID, c: C, p: P, body: DecisionIn | None = None) -> dict[str, Any]:
    return await c.governance.decide(p, approval_id, True, body.reason if body else None)


@router.post("/v1/approvals/{approval_id}/reject", operation_id="rejectRiskRequest")
async def reject(approval_id: UUID, c: C, p: P, body: DecisionIn | None = None) -> dict[str, Any]:
    return await c.governance.decide(p, approval_id, False, body.reason if body else None)


@router.get("/v1/models", operation_id="listModels")
async def models(c: C, p: P) -> dict[str, Any]:
    return await c.governance.report(p)


@router.post("/v1/models/{version}/deploy-challenger", operation_id="deployChallenger")
async def deploy_challenger(version: str, c: C, p: P) -> dict[str, Any]:
    return await c.governance.deploy_challenger(p, version)


@router.post("/v1/models/{version}/promote", status_code=202, operation_id="requestModelPromotion")
async def promote(version: str, c: C, p: P) -> dict[str, Any]:
    return await c.governance.request_promotion(p, version)


@router.post("/v1/models/reload", operation_id="reloadModels")
async def reload(c: C, p: P) -> dict[str, Any]:
    p.require(Role.SERVICE, Role.FRAUD_SUPERVISOR)
    return await c.governance.reload()


@router.get("/v1/drift/latest", operation_id="latestDrift")
async def drift_latest(c: C, p: P) -> dict[str, Any]:
    p.require(Role.FRAUD_ANALYST, Role.FRAUD_SUPERVISOR, Role.COMPLIANCE_OFFICER, Role.SERVICE)
    async with c.gov_store.unit() as tx:
        r = await tx.latest_drift()
    if not r:
        return {"report": None}
    r["id"], r["run_at"] = str(r["id"]), r["run_at"].isoformat()
    return {"report": r}


@router.post("/v1/drift/run", operation_id="runDrift")
async def drift_run(c: C, p: P) -> dict[str, Any]:
    p.require(Role.SERVICE, Role.FRAUD_SUPERVISOR)
    return await run_drift(c.gov_store, c.models.champion_model, c.clock)
