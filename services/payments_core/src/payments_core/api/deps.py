"""FastAPI dependencies: container, authenticated principal, actor and idempotency key."""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated

from fastapi import Depends, Header, Request
from pbip_common.auth import Principal
from pbip_common.errors import IdempotencyKeyRequired, Unauthorized

from payments_core.bootstrap import Container
from payments_core.domain.shared.actor import ActorInfo


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


def get_principal(
    request: Request,
    container: ContainerDep,
    authorization: Annotated[str | None, Header()] = None,
    x_device_id: Annotated[str | None, Header()] = None,
    x_client_ip: Annotated[str | None, Header()] = None,
) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized()
    principal = container.validator.validate(authorization.split(" ", 1)[1].strip())
    # Device and client IP are forwarded by the BFF; they are context, never authority.
    return replace(
        principal,
        device_id=(x_device_id or None) and x_device_id[:80],
        ip=x_client_ip or (request.client.host if request.client else None),
    )


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def actor_of(principal: Principal, request: Request) -> ActorInfo:
    kind = "CUSTOMER" if principal.is_customer else ("STAFF" if principal.is_staff else "SERVICE")
    return ActorInfo(
        kind,
        principal.subject,
        principal.ip,
        request.headers.get("user-agent"),
        principal.device_id,
    )


def idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str:
    if not idempotency_key or not 8 <= len(idempotency_key) <= 128:
        raise IdempotencyKeyRequired()
    return idempotency_key


IdempotencyKeyDep = Annotated[str, Depends(idempotency_key)]
