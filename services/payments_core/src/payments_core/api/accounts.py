"""Accounts and transaction history routes (customer-scoped)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from fastapi.responses import Response

from payments_core.api.deps import ContainerDep, PrincipalDep
from payments_core.api.schemas import AccountOut, AccountsOut, TransactionOut, TransactionsOut
from payments_core.domain.accounts.model import TransactionFilter

router = APIRouter(prefix="/v1/accounts", tags=["accounts"])


def _filter(
    date_from: date | None,
    date_to: date | None,
    q: str | None,
    category: str | None,
    direction: str | None,
    min_amount_minor: int | None,
    max_amount_minor: int | None,
) -> TransactionFilter:
    return TransactionFilter(
        date_from, date_to, q, category, direction, min_amount_minor, max_amount_minor
    )


@router.get("", response_model=AccountsOut, operation_id="listAccounts")
async def list_accounts(c: ContainerDep, principal: PrincipalDep) -> AccountsOut:
    return AccountsOut(items=[AccountOut.of(a) for a in await c.accounts.list_accounts(principal)])


@router.get(
    "/{account_id}/transactions", response_model=TransactionsOut, operation_id="listTransactions"
)
async def list_transactions(
    account_id: UUID,
    c: ContainerDep,
    principal: PrincipalDep,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
    q: Annotated[str | None, Query(max_length=64)] = None,
    category: Annotated[str | None, Query(max_length=32)] = None,
    direction: Literal["DR", "CR"] | None = None,
    min_amount_minor: Annotated[int | None, Query(ge=0)] = None,
    max_amount_minor: Annotated[int | None, Query(ge=0)] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> TransactionsOut:
    flt = _filter(date_from, date_to, q, category, direction, min_amount_minor, max_amount_minor)
    rows, nxt = await c.accounts.list_transactions(principal, account_id, flt, limit, cursor)
    return TransactionsOut(items=[TransactionOut.of(r) for r in rows], next_cursor=nxt)


@router.get("/{account_id}/transactions/export.csv", operation_id="exportTransactionsCsv")
async def export_csv(
    account_id: UUID,
    c: ContainerDep,
    principal: PrincipalDep,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to")] = None,
) -> Response:
    body = await c.accounts.export_csv(
        principal, account_id, _filter(date_from, date_to, None, None, None, None, None)
    )
    return Response(
        body,
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="aurora-transactions.csv"',
            "Cache-Control": "no-store",
        },
    )


internal = APIRouter(tags=["internal"])


@internal.get(
    "/v1/internal/customers/{customer_id}/financial-summary", operation_id="getFinancialSummary"
)
async def financial_summary(
    customer_id: UUID, c: ContainerDep, principal: PrincipalDep
) -> dict[str, object]:
    return await c.accounts.financial_summary(principal, customer_id)
