"""Assistant HTTP API (contract: contracts/openapi/intelligence.yaml)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response
from pbip_common.auth import Principal, Role
from pbip_common.errors import Unauthorized
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from intelligence.bootstrap import Container

router = APIRouter(tags=["assistant"])


def container(request: Request) -> Container:
    c: Container = request.app.state.container
    return c


def bearer(authorization: Annotated[str | None, Header()] = None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized()
    return authorization.split(" ", 1)[1].strip()


def principal(request: Request, token: Annotated[str, Depends(bearer)]) -> Principal:
    p: Principal = container(request).validator.validate(token)
    return p


C = Annotated[Container, Depends(container)]
P = Annotated[Principal, Depends(principal)]
T = Annotated[str, Depends(bearer)]


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=2000)


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: Literal["UP", "DOWN"]
    comment: str | None = Field(default=None, max_length=500)


class EvalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suite: Literal["golden", "attacks", "all"] = "all"


@router.post("/v1/assistant/conversations", operation_id="startConversation", status_code=201)
async def start(c: C, p: P) -> dict[str, Any]:
    return await c.assistant.start(p)


@router.get("/v1/assistant/conversations", operation_id="listConversations")
async def conversations(c: C, p: P) -> dict[str, Any]:
    return {"items": await c.assistant.conversations(p)}


@router.get("/v1/assistant/conversations/{conversation_id}", operation_id="getConversation")
async def conversation(conversation_id: UUID, c: C, p: P) -> dict[str, Any]:
    return await c.assistant.get(p, conversation_id)


@router.delete(
    "/v1/assistant/conversations/{conversation_id}",
    operation_id="deleteConversation",
    status_code=204,
)
async def delete(conversation_id: UUID, c: C, p: P) -> Response:
    await c.assistant.delete(p, conversation_id)
    return Response(status_code=204)


@router.post(
    "/v1/assistant/conversations/{conversation_id}/messages", operation_id="postAssistantMessage"
)
async def message(
    conversation_id: UUID, body: MessageIn, c: C, p: P, token: T
) -> EventSourceResponse:
    stream = c.assistant.turn(p, token, conversation_id, body.content)
    # The first event is awaited here so that 404 / 422 / 429 become problem+json responses
    # instead of a broken stream.
    first = await anext(stream)

    async def events() -> AsyncIterator[dict[str, str]]:
        yield {"event": first["event"], "data": json.dumps(first["data"])}
        async for e in stream:
            yield {"event": e["event"], "data": json.dumps(e["data"])}

    return EventSourceResponse(events(), ping=10)


@router.post(
    "/v1/assistant/messages/{message_id}/feedback",
    operation_id="assistantFeedback",
    status_code=204,
)
async def feedback(message_id: UUID, body: FeedbackIn, c: C, p: P) -> Response:
    await c.assistant.feedback(p, message_id, body.rating, body.comment)
    return Response(status_code=204)


@router.post("/v1/assistant/evals/run", operation_id="runAssistantEvals")
async def run_evals(body: EvalIn, c: C, p: P) -> dict[str, Any]:
    p.require(Role.DATA_ANALYST, Role.SERVICE)
    return await c.evals.run(body.suite)


@router.post("/v1/assistant/kb/reindex", operation_id="reindexKnowledgeBase")
async def reindex(c: C, p: P) -> dict[str, Any]:
    p.require(Role.SERVICE)
    return await c.reindex_kb()


@router.get("/v1/analytics/assistant", operation_id="assistantAnalytics")
async def analytics(c: C, p: P, days: int = 30) -> dict[str, Any]:
    p.require(Role.DATA_ANALYST, Role.COMPLIANCE_OFFICER)
    days = max(1, min(days, 90))
    body = await c.assistant_store.analytics(c.clock.now() - timedelta(days=days))
    return json.loads(json.dumps(body, default=str))  # type: ignore[no-any-return]


@router.get("/v1/analytics/assistant/conversations", operation_id="assistantReview")
async def review(c: C, p: P, rating: Literal["UP", "DOWN"] | None = None) -> dict[str, Any]:
    p.require(Role.DATA_ANALYST, Role.COMPLIANCE_OFFICER)
    rows = await c.assistant_store.review(rating)
    return {"items": json.loads(json.dumps(rows, default=str))}
