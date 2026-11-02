"""Idempotency for money movement, payee adds and case actions (CLAUDE.md rule 3).

Redis `SET NX` elects one executor per (customer, key); concurrent duplicates wait for its
stored response. The durable record lives in Postgres, written in the same transaction as the
state change, so a crash can never leave a change without its idempotency record.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

from pbip_common.errors import Conflict, DomainError, IdempotencyMismatch

from payments_core.domain.shared.tx import Tx, UnitOfWork
from payments_core.domain.transfers.ports import IdempotencyRepository

__all__ = ["IdempotencyService", "problem_body", "request_hash"]

LOCK_TTL_MS = 30_000
WAIT_TIMEOUT_S = 25.0


def problem_body(err: DomainError) -> dict[str, Any]:
    code = err.code.lower().replace("_", "-")
    return {
        "type": f"https://errors.aurora.example/{code}",
        "title": err.title,
        "status": err.status,
        "code": err.code,
        "detail": err.detail,
        **err.extra,
    }


def request_hash(scope: str, body: Any) -> str:
    raw = json.dumps(
        {"scope": scope, "body": body}, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(raw.encode()).hexdigest()


class IdempotencyService:
    def __init__(self, uow: UnitOfWork, redis: Any, ttl: timedelta = timedelta(hours=24)) -> None:
        self._uow = uow
        self._redis = redis
        self._ttl = ttl

    @staticmethod
    def _repo(tx: Tx) -> IdempotencyRepository:
        r: IdempotencyRepository = tx.repo("idempotency")
        return r

    async def _stored(self, customer_id: UUID, key: str) -> dict[str, Any] | None:
        async with self._uow() as tx:
            return await self._repo(tx).get(customer_id, key)

    @staticmethod
    def _check(record: dict[str, Any], req_hash: str) -> tuple[int, Any]:
        if record["request_hash"] != req_hash:
            raise IdempotencyMismatch()
        return int(record["response_status"]), record["response_body"]

    async def run(
        self,
        customer_id: UUID,
        key: str,
        req_hash: str,
        fn: Callable[[Tx], Awaitable[tuple[int, Any]]],
    ) -> tuple[int, Any]:
        """Execute `fn` once per (customer, key). `fn` runs inside the transaction that also
        stores the response; replays return the stored (status, body)."""
        if (rec := await self._stored(customer_id, key)) is not None:
            return self._check(rec, req_hash)
        lock_key = f"idem:{customer_id}:{key}"
        if not await self._redis.set(lock_key, req_hash, nx=True, px=LOCK_TTL_MS):
            return await self._await_other(customer_id, key, req_hash, lock_key)
        try:
            if (rec := await self._stored(customer_id, key)) is not None:
                return self._check(rec, req_hash)
            try:
                async with self._uow() as tx:
                    status, body = await fn(tx)
                    now = tx.clock.now()
                    await self._repo(tx).save(
                        customer_id, key, req_hash, status, body, now + self._ttl, now
                    )
            except DomainError as err:
                # Business rejections are part of the contract: replay them identically.
                if err.status < 500:
                    async with self._uow() as tx:
                        now = tx.clock.now()
                        await self._repo(tx).save(
                            customer_id,
                            key,
                            req_hash,
                            err.status,
                            problem_body(err),
                            now + self._ttl,
                            now,
                        )
                raise
            return status, body
        finally:
            await self._redis.delete(lock_key)

    async def _await_other(
        self, customer_id: UUID, key: str, req_hash: str, lock_key: str
    ) -> tuple[int, Any]:
        holder = await self._redis.get(lock_key)
        if isinstance(holder, bytes):
            holder = holder.decode()
        if holder is not None and holder != req_hash:
            raise IdempotencyMismatch()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + WAIT_TIMEOUT_S
        delay = 0.02
        while loop.time() < deadline:
            if (rec := await self._stored(customer_id, key)) is not None:
                return self._check(rec, req_hash)
            if not await self._redis.exists(lock_key):
                # The executor failed without storing a response (e.g. validation error).
                rec = await self._stored(customer_id, key)
                if rec is not None:
                    return self._check(rec, req_hash)
                raise Conflict("The original request did not complete; please retry.")
            await asyncio.sleep(delay)
            delay = min(delay * 1.5, 0.25)
        raise Conflict("The original request is still in progress; please retry.")
