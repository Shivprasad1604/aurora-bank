"""risk_engine HTTP API (contract: contracts/openapi/risk-engine.yaml)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pbip_common.auth import Principal, Role
from pbip_common.errors import Unauthorized
from pbip_common.money import MoneyModel
from pydantic import BaseModel, ConfigDict, Field

from risk_engine.application.scoring import ScoreRequest
from risk_engine.bootstrap import Container

router = APIRouter(tags=["scoring"])
READERS = (Role.SERVICE, Role.FRAUD_ANALYST, Role.FRAUD_SUPERVISOR, Role.COMPLIANCE_OFFICER)


def container(request: Request) -> Container:
    c: Container = request.app.state.container
    return c


def principal(request: Request, authorization: Annotated[str | None, Header()] = None) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized()
    p: Principal = container(request).validator.validate(authorization.split(" ", 1)[1].strip())
    return p


C = Annotated[Container, Depends(container)]
P = Annotated[Principal, Depends(principal)]


class ScoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject_type: Literal["TRANSFER", "PAYEE_ADD", "LOGIN"]
    subject_id: UUID
    customer_id: UUID
    amount: MoneyModel
    transfer_type: Literal["OWN", "INTERNAL", "EXTERNAL"]
    source_account_id: UUID | None = None
    payee_id: UUID | None = None
    device_id: str | None = Field(default=None, max_length=80)
    city: str | None = Field(default=None, max_length=60)
    ip: str | None = Field(default=None, max_length=45)
    questionnaire_flag: bool = False
    occurred_at: datetime | None = None


@router.post("/v1/score", operation_id="score")
async def score(body: ScoreIn, c: C, p: P) -> dict[str, Any]:
    p.require(Role.SERVICE)
    return await c.scoring.score(
        ScoreRequest(
            subject_type=body.subject_type,
            subject_id=str(body.subject_id),
            customer_id=str(body.customer_id),
            amount_minor=body.amount.amount_minor,
            transfer_type=body.transfer_type,
            source_account_id=str(body.source_account_id) if body.source_account_id else None,
            payee_id=str(body.payee_id) if body.payee_id else None,
            device_id=body.device_id,
            city=body.city,
            questionnaire_flag=body.questionnaire_flag,
            occurred_at=body.occurred_at,
        )
    )


@router.get("/v1/assessments/{assessment_id}", operation_id="getAssessment")
async def get_assessment(assessment_id: UUID, c: C, p: P) -> dict[str, Any]:
    p.require(*READERS)
    return await c.scoring.get(assessment_id)


@router.get("/v1/assessments/{assessment_id}/explain", operation_id="explainAssessment")
async def explain(assessment_id: UUID, c: C, p: P) -> dict[str, Any]:
    p.require(*READERS)
    return await c.scoring.explain(assessment_id)
