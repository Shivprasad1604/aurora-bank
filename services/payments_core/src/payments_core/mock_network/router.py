"""HTTP API of the mock network: /mock-network/v1/* (contracts/openapi/mock-network.yaml)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request
from pbip_common.auth import Principal, Role
from pbip_common.errors import Forbidden, NotFound, Unauthorized
from pbip_common.money import MoneyModel
from pydantic import BaseModel, ConfigDict, Field

from payments_core.mock_network.network import MockNetwork

router = APIRouter(prefix="/mock-network/v1", tags=["network"])


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LookupIn(_Strict):
    bank_code: str = Field(pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")
    account_number: str = Field(pattern=r"^[0-9]{9,18}$")


class PaymentIn(_Strict):
    originator_ref: str = Field(min_length=8, max_length=64)
    amount: MoneyModel
    bank_code: str = Field(pattern=r"^[A-Z]{4}0[A-Z0-9]{6}$")
    account_number: str = Field(pattern=r"^[0-9]{9,18}$")
    callback_url: str = Field(max_length=300)


class BehaviourIn(_Strict):
    settle_delay_min_s: float | None = Field(None, ge=0)
    settle_delay_max_s: float | None = Field(None, ge=0)
    reject_rate: float | None = Field(None, ge=0, le=1)
    timeout_rate: float | None = Field(None, ge=0, le=1)
    forced: dict[str, str] | None = None


def network_of(request: Request) -> MockNetwork:
    net: MockNetwork = request.app.state.container.extras["mock_network"]
    return net


def caller(request: Request, authorization: Annotated[str | None, Header()] = None) -> Principal:
    """Only other services (client-credentials tokens with role SERVICE) may call the network."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized()
    p: Principal = request.app.state.container.validator.validate(authorization.split(" ", 1)[1])
    p.require(Role.SERVICE)
    return p


Net = Annotated[MockNetwork, Depends(network_of)]
Caller = Annotated[Principal, Depends(caller)]


@router.post("/name-lookup", operation_id="networkNameLookup")
async def name_lookup(body: LookupIn, net: Net, _: Caller) -> dict[str, Any]:
    name = await net.name_lookup(body.bank_code, body.account_number)
    return {"found": name is not None, "holder_name": name}


@router.post("/payments", status_code=202, operation_id="networkSubmitPayment")
async def submit(body: PaymentIn, net: Net, _: Caller) -> dict[str, Any]:
    return await net.submit(
        body.originator_ref,
        body.amount.amount_minor,
        body.bank_code,
        body.account_number,
        body.callback_url,
    )


@router.get("/payments/{ref}", operation_id="networkGetPayment")
async def get_payment(ref: str, net: Net, _: Caller) -> dict[str, Any]:
    p = await net.get(ref)
    if p is None:
        raise NotFound("payment not found")
    return p


@router.post("/admin/behaviour", operation_id="networkSetBehaviour")
async def set_behaviour(body: BehaviourIn, request: Request, net: Net, _: Caller) -> dict[str, Any]:
    if request.app.state.container.settings.is_prod:
        raise Forbidden("behaviour overrides are disabled in production")
    from dataclasses import asdict

    return asdict(await net.set_behaviour(body.model_dump()))
