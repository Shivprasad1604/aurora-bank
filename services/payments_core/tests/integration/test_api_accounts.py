from datetime import timedelta

import httpx
import pytest
from payments_core.application.ledger.service import (
    Direction,
    JournalDraft,
    JournalType,
    Posting,
    SystemAccount,
)
from payments_core.bootstrap import Container
from pbip_common.money import Money
from pbip_common.testing import TokenIssuer

pytestmark = pytest.mark.integration


async def _spend(c: Container, ledger_id, amount: int, merchant: str, code: str) -> None:
    async with c.uow() as tx:
        clearing = await tx.ledger.system_account(SystemAccount.NETWORK_CLEARING)
        await c.ledger.post(
            tx,
            JournalDraft(
                JournalType.SEED,
                (
                    Posting(ledger_id, Direction.DR, Money(amount)),
                    Posting(clearing, Direction.CR, Money(amount)),
                ),
                merchant,
                "seed",
                channel="CARD",
                merchant=merchant,
                merchant_code=code,
            ),
        )
    c.clock.advance(timedelta(minutes=1))  # type: ignore[attr-defined]


async def test_list_accounts_and_history(
    client: httpx.AsyncClient, container: Container, opener, issuer: TokenIssuer
) -> None:
    a = await opener(10_000_00)
    await _spend(container, a.ledger_account_id, 450_00, "Spice Route Kitchen", "5812")
    await _spend(container, a.ledger_account_id, 1_200_00, "FreshCart", "5411")
    await _spend(container, a.ledger_account_id, 300_00, "Tandoor House", "5812")
    h = issuer.headers(sub=str(a.customer_id))

    r = await client.get("/v1/accounts", headers=h)
    assert r.status_code == 200
    acct = r.json()["items"][0]
    assert acct["available_balance"] == {"amount_minor": 8_050_00, "currency": "INR"}
    assert acct["last4"] == a.account_number[-4:]
    assert a.account_number not in r.text  # full number never returned

    r = await client.get(
        f"/v1/accounts/{a.account_id}/transactions", headers=h, params={"limit": 2}
    )
    body = r.json()
    assert [x["description"] for x in body["items"]] == ["Tandoor House", "FreshCart"]
    assert body["next_cursor"]
    r2 = await client.get(
        f"/v1/accounts/{a.account_id}/transactions",
        headers=h,
        params={"limit": 2, "cursor": body["next_cursor"]},
    )
    assert [x["description"] for x in r2.json()["items"]] == [
        "Spice Route Kitchen",
        "Opening balance",
    ]

    dining = await client.get(
        f"/v1/accounts/{a.account_id}/transactions", headers=h, params={"category": "Dining"}
    )
    assert {x["category"] for x in dining.json()["items"]} == {"Dining"}
    assert len(dining.json()["items"]) == 2
    text_q = await client.get(
        f"/v1/accounts/{a.account_id}/transactions",
        headers=h,
        params={"q": "fresh", "direction": "DR", "min_amount_minor": 1000_00},
    )
    assert [x["description"] for x in text_q.json()["items"]] == ["FreshCart"]

    csv = await client.get(f"/v1/accounts/{a.account_id}/transactions/export.csv", headers=h)
    assert csv.status_code == 200
    assert csv.headers["content-type"].startswith("text/csv")
    assert "Spice Route Kitchen" in csv.text and "450.00" in csv.text


async def test_idor_other_customers_account_is_404(
    client: httpx.AsyncClient, opener, issuer: TokenIssuer
) -> None:
    mine = await opener(100)
    theirs = await opener(100)
    h = issuer.headers(sub=str(mine.customer_id))
    for path in (
        f"/v1/accounts/{theirs.account_id}/transactions",
        f"/v1/accounts/{theirs.account_id}/transactions/export.csv",
    ):
        r = await client.get(path, headers=h)
        assert r.status_code == 404
        assert r.json()["code"] == "NOT_FOUND"


async def test_authn_and_role_checks(
    client: httpx.AsyncClient, opener, issuer: TokenIssuer
) -> None:
    a = await opener(100)
    assert (await client.get("/v1/accounts")).status_code == 401
    bad = {"Authorization": "Bearer not-a-token"}
    assert (await client.get("/v1/accounts", headers=bad)).status_code == 401
    staff = issuer.headers(sub=str(a.customer_id), roles=["FRAUD_ANALYST"])
    assert (await client.get("/v1/accounts", headers=staff)).status_code == 403
    unknown = issuer.headers()  # valid customer token with no customer profile
    assert (await client.get("/v1/accounts", headers=unknown)).status_code == 403


async def test_audit_and_reconciliation_endpoints_require_roles(
    client: httpx.AsyncClient, issuer: TokenIssuer
) -> None:
    cust = issuer.headers(roles=["CUSTOMER"])
    assert (await client.get("/v1/ops/audit", headers=cust)).status_code == 403
    assert (await client.post("/v1/ops/audit/verify", headers=cust)).status_code == 403
    assert (await client.post("/v1/internal/reconciliation/run", headers=cust)).status_code == 403
    comp = issuer.headers(roles=["COMPLIANCE_OFFICER"])
    v = await client.post("/v1/ops/audit/verify", headers=comp)
    assert v.status_code == 200 and v.json()["valid"] is True
    svc = issuer.headers(roles=["SERVICE"])
    rec = await client.post("/v1/internal/reconciliation/run", headers=svc)
    assert rec.status_code == 200 and rec.json()["breaks_found"] == 0


async def test_internal_financial_summary_is_service_only(
    client, container, opener, issuer
) -> None:
    a = await opener(12_345_00)
    r = await client.get(
        f"/v1/internal/customers/{a.customer_id}/financial-summary",
        headers=issuer.headers(roles=("SERVICE",)),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_available"] == {"amount_minor": 12_345_00, "currency": "INR"}
    assert len(body["accounts"]) == 1
    r = await client.get(
        f"/v1/internal/customers/{a.customer_id}/financial-summary",
        headers=issuer.headers(roles=("CUSTOMER",)),
    )
    assert r.status_code == 403
