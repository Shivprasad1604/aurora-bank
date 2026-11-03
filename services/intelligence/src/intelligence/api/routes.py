"""intelligence HTTP API (contract: contracts/openapi/intelligence.yaml)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from pbip_common.auth import Principal
from pbip_common.errors import NotFound, Unauthorized, ValidationFailed
from pbip_common.money import MoneyModel
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from intelligence.bootstrap import Container
from intelligence.domain.collect import MAX_BYTES

router = APIRouter()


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
Purpose = Literal["ANALYTICS", "PERSONALISATION", "ASSISTANT_HISTORY"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PurposeIn(Strict):
    purpose: Purpose
    granted: bool


class ConsentsIn(Strict):
    purposes: list[PurposeIn] = Field(max_length=3)
    notice_version: str = Field(max_length=20)


class ClickEventIn(BaseModel):
    # Unknown keys are ignored here and dropped by the whitelist; values are re-validated there.
    model_config = ConfigDict(extra="ignore")
    event_name: str = Field(max_length=30)
    session_id: str = Field(max_length=64)
    page: str | None = Field(default=None, max_length=128)
    element_id: str | None = Field(default=None, max_length=64)
    product_id: str | None = Field(default=None, max_length=64)
    recommendation_id: str | None = Field(default=None, max_length=64)
    properties: dict[str, Any] = Field(default_factory=dict, max_length=12)
    device_type: str | None = Field(default=None, max_length=10)
    occurred_at: datetime | None = None


class CollectIn(Strict):
    events: list[ClickEventIn] = Field(max_length=50)


class EmiIn(Strict):
    principal: MoneyModel
    annual_rate_bps: int = Field(ge=1, le=5000)
    tenure_months: int = Field(ge=1, le=360)


class LoanIn(Strict):
    product_id: str = Field(max_length=20)
    amount: MoneyModel
    tenure_months: int = Field(ge=1, le=360)


class RiskAnswersIn(Strict):
    answers: dict[str, int] = Field(max_length=8)


class FeedbackIn(Strict):
    type: Literal["IMPRESSION", "CLICK", "DISMISS", "APPLY"]
    reason: str | None = Field(default=None, max_length=200)


# consent & privacy -----------------------------------------------------------
@router.get("/v1/consents", operation_id="getConsents", tags=["consent"])
async def get_consents(c: C, p: P) -> dict[str, Any]:
    return await c.intel.consents(p)


@router.put("/v1/consents", operation_id="putConsents", tags=["consent"])
async def put_consents(body: ConsentsIn, c: C, p: P) -> dict[str, Any]:
    return await c.intel.put_consents(
        p, [(x.purpose, x.granted) for x in body.purposes], body.notice_version
    )


@router.post("/v1/privacy/export", operation_id="privacyExport", tags=["consent"])
async def privacy_export(c: C, p: P) -> dict[str, Any]:
    return await c.intel.export(p)


@router.post("/v1/collect", operation_id="collectEvents", tags=["collect"], status_code=202)
async def collect(
    request: Request,
    c: C,
    p: P,
    x_client_ip: Annotated[str | None, Header()] = None,
) -> dict[str, int]:
    raw = await request.body()
    if len(raw) > MAX_BYTES:
        raise ValidationFailed("batch too large", max_bytes=MAX_BYTES)
    try:
        body = CollectIn.model_validate_json(raw)
    except ValidationError as exc:
        raise ValidationFailed("invalid batch", errors=exc.error_count()) from exc
    return await c.intel.collect(p, [e.model_dump() for e in body.events], len(raw), x_client_ip)


# insights ------------------------------------------------------------------------
@router.get("/v1/insights/summary", operation_id="insightsSummary", tags=["insights"])
async def insights_summary(c: C, p: P) -> dict[str, Any]:
    return await c.intel.insights_summary(p)


@router.get("/v1/insights/spending", operation_id="insightsSpending", tags=["insights"])
async def insights_spending(c: C, p: P) -> dict[str, Any]:
    return await c.intel.spending(p)


# products & loans ----------------------------------------------------------------
@router.get("/v1/products", operation_id="listProducts", tags=["products"])
async def list_products(
    c: C, p: P, family: Literal["LOAN", "INVESTMENT", "SAVINGS", "INSURANCE"] | None = None
) -> dict[str, Any]:
    return {"items": await c.intel.products(family)}


@router.get("/v1/products/{product_id}", operation_id="getProduct", tags=["products"])
async def get_product(product_id: str, c: C, p: P) -> dict[str, Any]:
    return await c.intel.product(product_id)


@router.post("/v1/loans/emi", operation_id="calculateEmi", tags=["loans"])
async def loan_emi(body: EmiIn, c: C, p: P) -> dict[str, Any]:
    return c.intel.emi_quote(body.principal.amount_minor, body.annual_rate_bps, body.tenure_months)


@router.post("/v1/loans/eligibility", operation_id="loanEligibility", tags=["loans"])
async def loan_eligibility(body: LoanIn, c: C, p: P) -> dict[str, Any]:
    return await c.intel.eligibility(
        p, body.product_id, body.amount.amount_minor, body.tenure_months
    )


@router.post(
    "/v1/loans/applications",
    operation_id="submitLoanApplication",
    tags=["loans"],
    status_code=201,
)
async def loan_apply(body: LoanIn, c: C, p: P) -> dict[str, Any]:
    return await c.intel.apply_loan(
        p, body.product_id, body.amount.amount_minor, body.tenure_months
    )


@router.get("/v1/loans/applications", operation_id="listLoanApplications", tags=["loans"])
async def loan_applications(c: C, p: P) -> dict[str, Any]:
    return {"items": await c.intel.applications(p)}


# risk profile ----------------------------------------------------------------------
@router.get("/v1/risk-profile/questionnaire", operation_id="riskQuestionnaire", tags=["products"])
async def risk_questionnaire(c: C, p: P) -> dict[str, Any]:
    return c.intel.questionnaire()


@router.post("/v1/risk-profile", operation_id="submitRiskProfile", tags=["products"])
async def risk_profile_submit(body: RiskAnswersIn, c: C, p: P) -> dict[str, Any]:
    return await c.intel.submit_risk_profile(p, body.answers)


@router.get("/v1/risk-profile", operation_id="getRiskProfile", tags=["products"])
async def risk_profile(c: C, p: P) -> dict[str, Any]:
    return await c.intel.risk_profile(p)


# recommendations ------------------------------------------------------------------
@router.get("/v1/recommendations", operation_id="getRecommendations", tags=["recommendations"])
async def recommendations(c: C, p: P) -> dict[str, Any]:
    return await c.intel.recommendations(p)


@router.post(
    "/v1/recommendations/{rec_id}/feedback",
    operation_id="recommendationFeedback",
    tags=["recommendations"],
    status_code=204,
)
async def recommendation_feedback(rec_id: UUID, body: FeedbackIn, c: C, p: P) -> Response:
    await c.intel.feedback(p, rec_id, body.type, body.reason)
    return Response(status_code=204)


# staff analytics -------------------------------------------------------------------
@router.get("/v1/analytics/{name}", operation_id="analytics", tags=["analytics"])
async def analytics(name: str, c: C, p: P) -> Any:
    a = c.analytics
    handlers = {
        "overview": a.overview,
        "engagement": a.engagement,
        "spend": a.spend,
        "segments": a.segments,
        "product-affinity": a.product_affinity,
        "recommendations": a.reco_performance,
    }
    if name not in handlers:
        raise NotFound("unknown analytics view")
    return await handlers[name](p)
