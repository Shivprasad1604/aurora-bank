"""Payees, transfers (incl. SSE), notifications, network callback and dev OTP inbox routes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from pbip_common.auth import Principal
from pbip_common.crypto import constant_time_equals
from pbip_common.errors import Forbidden, NotFound, Unauthorized
from pbip_common.money import MoneyModel
from pbip_common.pagination import decode_cursor, encode_cursor
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from payments_core.api.deps import ContainerDep, IdempotencyKeyDep, PrincipalDep, actor_of
from payments_core.application.auth_challenges.service import OtpFailure
from payments_core.application.idempotency.service import problem_body, request_hash
from payments_core.application.transfers.service import CreateTransfer
from payments_core.bootstrap import Container
from payments_core.domain.payees.model import PayeeView
from payments_core.domain.transfers.model import QUESTIONS, TERMINAL, TransferStatus
from payments_core.mock_network.network import sign

router = APIRouter(tags=["payments"])
ACCT = r"^[0-9]{9,18}$"
BANK = r"^[A-Z]{4}0[A-Z0-9]{6}$"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NameCheckIn(Strict):
    display_name: str = Field(min_length=2, max_length=70)
    account_number: str = Field(pattern=ACCT)
    bank_code: str = Field(pattern=BANK)


class PayeeCreateIn(NameCheckIn):
    no_match_acknowledged: bool = False
    close_match_confirmed: bool = False


class OtpIn(Strict):
    otp: str = Field(pattern=r"^[0-9]{6}$")


class TransferIn(Strict):
    source_account_id: UUID
    payee_id: UUID | None = None
    destination_account_id: UUID | None = None
    amount: MoneyModel
    reference: str = Field(default="", max_length=35)


class ConfirmIn(Strict):
    otp: str | None = Field(default=None, pattern=r"^[0-9]{6}$")


class QuestionnaireIn(Strict):
    asked_to_move_money: bool
    contacted_unexpectedly: bool
    promised_returns: bool


def payee_out(p: PayeeView) -> dict[str, Any]:
    return {
        "id": p.id,
        "display_name": p.display_name,
        "last4": p.last4,
        "bank_code": p.bank_code,
        "is_internal": p.is_internal,
        "status": p.status.value,
        "cooling_until": p.cooling_until.isoformat() if p.cooling_until else None,
        "name_check_result": p.name_check_result,
        "matched_name_masked": p.matched_name_masked,
        "no_match_acknowledged": p.no_match_acknowledged,
        "created_at": p.created_at.isoformat(),
    }


def _reply(status: int, body: Any) -> Response:
    """Canonical JSON (sorted keys) so a replay is byte-identical to the original response,
    regardless of how the stored copy was re-ordered by JSONB."""
    media = "application/problem+json" if status >= 400 else "application/json"
    content = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return Response(content, status_code=status, media_type=media)


async def _customer_id(c: Container, principal: Principal) -> UUID:
    async with c.uow() as tx:
        return (await c.accounts.resolve_customer(tx, principal)).customer_id


# ------------------------------------------------------------------ payees
@router.get("/v1/payees", operation_id="listPayees")
async def list_payees(c: ContainerDep, principal: PrincipalDep) -> dict[str, Any]:
    return {"items": [payee_out(p) for p in await c.payees.list(principal)]}


@router.post("/v1/payees/name-check", operation_id="nameCheck")
async def name_check(body: NameCheckIn, c: ContainerDep, principal: PrincipalDep) -> dict[str, Any]:
    r = await c.payees.name_check(principal, body.display_name, body.account_number, body.bank_code)
    return {
        "result": r.result.value,
        "score": r.score,
        "matched_name_masked": r.matched_name_masked,
        "warning": r.warning,
    }


@router.post("/v1/payees", operation_id="startPayeeAdd")
async def start_payee_add(
    body: PayeeCreateIn, c: ContainerDep, principal: PrincipalDep, key: IdempotencyKeyDep
) -> Response:
    h = request_hash("payee_add", body.model_dump())

    async def fn(tx: Any) -> tuple[int, Any]:
        return 201, await c.payees.start_add(
            tx,
            principal,
            body.display_name,
            body.account_number,
            body.bank_code,
            body.no_match_acknowledged,
            body.close_match_confirmed,
        )

    return _reply(*await c.idempotency.run(await _customer_id(c, principal), key, h, fn))


@router.post("/v1/payees/{payee_id}/confirm", operation_id="confirmPayee")
async def confirm_payee(
    payee_id: UUID,
    body: OtpIn,
    request: Request,
    c: ContainerDep,
    principal: PrincipalDep,
    key: IdempotencyKeyDep,
) -> Response:
    h = request_hash(f"payee_confirm:{payee_id}", body.model_dump())
    actor = actor_of(principal, request)

    async def fn(tx: Any) -> tuple[int, Any]:
        try:
            return 200, payee_out(await c.payees.confirm(tx, principal, actor, payee_id, body.otp))
        except OtpFailure as f:  # commit the attempt count, then report the error
            return f.error.status, problem_body(f.error)

    return _reply(*await c.idempotency.run(await _customer_id(c, principal), key, h, fn))


@router.post("/v1/payees/{payee_id}/otp/resend", status_code=202, operation_id="resendPayeeOtp")
async def resend_payee_otp(
    payee_id: UUID, c: ContainerDep, principal: PrincipalDep
) -> dict[str, Any]:
    exp = await c.payees.resend_otp(principal, payee_id)
    return {"challenge_expires_at": exp.isoformat()}


@router.delete("/v1/payees/{payee_id}", status_code=204, operation_id="deletePayee")
async def delete_payee(
    payee_id: UUID, request: Request, c: ContainerDep, principal: PrincipalDep
) -> Response:
    await c.payees.delete(principal, actor_of(principal, request), payee_id)
    return Response(status_code=204)


# --------------------------------------------------------------- transfers
@router.post("/v1/transfers", operation_id="createTransfer")
async def create_transfer(
    body: TransferIn,
    request: Request,
    c: ContainerDep,
    principal: PrincipalDep,
    key: IdempotencyKeyDep,
) -> Response:
    h = request_hash("transfer_create", body.model_dump(mode="json"))
    actor = actor_of(principal, request)
    cmd = CreateTransfer(
        body.source_account_id,
        body.amount.to_money(),
        body.reference,
        body.payee_id,
        body.destination_account_id,
    )

    async def fn(tx: Any) -> tuple[int, Any]:
        return 201, await c.transfers.create(tx, principal, actor, cmd, key, h)

    return _reply(*await c.idempotency.run(await _customer_id(c, principal), key, h, fn))


@router.get("/v1/transfers", operation_id="listTransfers")
async def list_transfers(
    c: ContainerDep,
    principal: PrincipalDep,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> dict[str, Any]:
    after = None
    if (cur := decode_cursor(cursor)) is not None:
        after = (datetime.fromisoformat(cur["t"]), UUID(cur["i"]))
    rows = await c.transfers.list(principal, limit + 1, after)
    nxt = None
    if len(rows) > limit:
        rows = rows[:limit]
        nxt = encode_cursor({"t": rows[-1]["created_at"], "i": rows[-1]["id"]})
    return {"items": rows, "next_cursor": nxt}


@router.get("/v1/transfers/questions", operation_id="transferQuestions")
async def questions(_: PrincipalDep) -> dict[str, Any]:
    return {"items": [{"key": k, "text": t} for k, t in QUESTIONS]}


@router.get("/v1/transfers/{transfer_id}", operation_id="getTransfer")
async def get_transfer(
    transfer_id: UUID, c: ContainerDep, principal: PrincipalDep
) -> dict[str, Any]:
    return await c.transfers.get(principal, transfer_id)


@router.post("/v1/transfers/{transfer_id}/questionnaire", operation_id="submitQuestionnaire")
async def submit_questionnaire(
    transfer_id: UUID,
    body: QuestionnaireIn,
    request: Request,
    c: ContainerDep,
    principal: PrincipalDep,
) -> dict[str, Any]:
    return await c.transfers.submit_questionnaire(
        principal, actor_of(principal, request), transfer_id, body.model_dump()
    )


@router.post(
    "/v1/transfers/{transfer_id}/otp/resend", status_code=202, operation_id="resendTransferOtp"
)
async def resend_transfer_otp(
    transfer_id: UUID, c: ContainerDep, principal: PrincipalDep
) -> dict[str, Any]:
    return await c.transfers.resend_otp(principal, transfer_id)


@router.post("/v1/transfers/{transfer_id}/confirm", operation_id="confirmTransfer")
async def confirm_transfer(
    transfer_id: UUID,
    body: ConfirmIn,
    request: Request,
    c: ContainerDep,
    principal: PrincipalDep,
    key: IdempotencyKeyDep,
) -> Response:
    h = request_hash(f"transfer_confirm:{transfer_id}", body.model_dump())
    actor = actor_of(principal, request)

    async def fn(tx: Any) -> tuple[int, Any]:
        try:
            return 200, await c.transfers.confirm(tx, principal, actor, transfer_id, body.otp)
        except OtpFailure as f:
            return f.error.status, problem_body(f.error)

    return _reply(*await c.idempotency.run(await _customer_id(c, principal), key, h, fn))


@router.post("/v1/transfers/{transfer_id}/cancel", operation_id="cancelTransfer")
async def cancel_transfer(
    transfer_id: UUID, request: Request, c: ContainerDep, principal: PrincipalDep
) -> dict[str, Any]:
    return await c.transfers.cancel(principal, actor_of(principal, request), transfer_id)


@router.get("/v1/transfers/{transfer_id}/events", operation_id="streamTransferEvents")
async def transfer_events(
    transfer_id: UUID, c: ContainerDep, principal: PrincipalDep
) -> EventSourceResponse:
    status = await c.transfers.status_of(principal, transfer_id)  # 404 for others' transfers

    async def stream() -> AsyncIterator[dict[str, str]]:
        yield {
            "event": "status",
            "data": json.dumps({"transfer_id": str(transfer_id), "status": status}),
        }
        if TransferStatus(status) in TERMINAL:
            return
        pubsub = c.redis.pubsub()
        await pubsub.subscribe(f"transfer:{transfer_id}")
        try:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + 300
            while loop.time() < deadline:
                msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if msg is None:
                    continue
                data = msg["data"].decode() if isinstance(msg["data"], bytes) else msg["data"]
                yield {"event": "status", "data": data}
                if TransferStatus(json.loads(data)["status"]) in TERMINAL:
                    return
        finally:
            await pubsub.unsubscribe()
            await pubsub.aclose()

    return EventSourceResponse(stream(), ping=15)


# ----------------------------------------------------------- notifications
@router.get("/v1/notifications", operation_id="listNotifications")
async def list_notifications(c: ContainerDep, principal: PrincipalDep) -> dict[str, Any]:
    async with c.uow() as tx:
        customer = await c.accounts.resolve_customer(tx, principal)
        rows = await c.notifications.list(tx, customer.customer_id)
    items = [
        {
            "id": str(r["id"]),
            "type": r["type"],
            "title": r["title"],
            "body": r["body"],
            "read_at": r["read_at"].isoformat() if r["read_at"] else None,
            "related_entity": r["related_entity"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]
    return {"items": items, "unread": sum(1 for i in items if i["read_at"] is None)}


@router.post(
    "/v1/notifications/{notification_id}/read", status_code=204, operation_id="markNotificationRead"
)
async def mark_read(notification_id: UUID, c: ContainerDep, principal: PrincipalDep) -> Response:
    async with c.uow() as tx:
        customer = await c.accounts.resolve_customer(tx, principal)
        await c.notifications.mark_read(tx, customer.customer_id, notification_id)
    return Response(status_code=204)


@router.get("/v1/dev/otp-inbox", operation_id="devOtpInbox", include_in_schema=False)
async def dev_otp_inbox(c: ContainerDep, principal: PrincipalDep) -> dict[str, Any]:
    if c.settings.env not in ("dev", "test"):
        raise NotFound()
    customer_id = await _customer_id(c, principal)
    return {"items": await c.dev_inbox.list(str(customer_id))}


# --------------------------------------------------------- network callback
@router.post(
    "/v1/internal/network/callbacks",
    status_code=204,
    operation_id="networkCallback",
    tags=["internal"],
)
async def network_callback(request: Request, c: ContainerDep) -> Response:
    body = await request.body()
    secret = c.settings.network_callback_secret.get_secret_value().encode()
    sig = request.headers.get("x-signature", "")
    if not sig or not constant_time_equals(sig, sign(secret, body)):
        raise Unauthorized("invalid signature")
    data = json.loads(body)
    if data.get("status") not in ("SETTLED", "REJECTED"):
        raise Forbidden("unexpected status")
    await c.transfers.on_network_result(
        UUID(data["originator_ref"]), data["status"], data.get("reject_reason")
    )
    return Response(status_code=204)
