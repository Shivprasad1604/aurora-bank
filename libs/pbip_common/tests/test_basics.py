from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pbip_common.clock import FixedClock, format_display_date
from pbip_common.crypto import EnvelopeCipher, hmac_hex
from pbip_common.errors import InsufficientFunds, NotFound
from pbip_common.ids import uuid7, uuid7_ms
from pbip_common.logging import mask_pii, mask_text
from pbip_common.money import MoneyModel
from pbip_common.pagination import decode_cursor, encode_cursor
from pbip_common.web import create_app
from pydantic import BaseModel


def test_uuid7_monotonic_and_version() -> None:
    ids = [uuid7() for _ in range(5000)]
    assert ids == sorted(ids)
    assert len(set(ids)) == len(ids)
    assert all(u.version == 7 for u in ids)


def test_uuid7_timestamp() -> None:
    u = uuid7(now_ms=1_800_000_000_000)
    assert uuid7_ms(u) >= 1_800_000_000_000


def test_fixed_clock() -> None:
    c = FixedClock(datetime(2026, 1, 1, tzinfo=UTC))
    c.advance(timedelta(minutes=5))
    assert c.now() == datetime(2026, 1, 1, 0, 5, tzinfo=UTC)
    with pytest.raises(ValueError):
        FixedClock(datetime(2026, 1, 1))


def test_display_date_ist() -> None:
    assert format_display_date(datetime(2026, 11, 2, 20, 0, tzinfo=UTC)) == "03 Nov 2026"


def test_log_masking() -> None:
    event = {
        "event": "x",
        "account_number": "123456789012",
        "otp": "123456",
        "note": "mail asha@example.com call 9876543210 acct 123456789012345",
        "nested": {"authorization": "Bearer abc", "ok": "fine"},
    }
    out = mask_pii(None, "info", dict(event))
    assert out["account_number"] == "***"
    assert out["otp"] == "***"
    assert "asha@example.com" not in out["note"]
    assert "9876543210" not in out["note"]
    assert "123456789012345" not in out["note"]
    assert out["nested"]["authorization"] == "***"
    assert out["nested"]["ok"] == "fine"
    assert "Bearer ***" in mask_text("Authorization: Bearer eyJhbGciOi.x.y")


def test_crypto_roundtrip_and_hmac() -> None:
    c = EnvelopeCipher(b"k" * 32)
    token = c.encrypt("123456789012")
    assert "123456789012" not in token
    assert c.decrypt(token) == "123456789012"
    assert c.encrypt("x") != c.encrypt("x")  # fresh nonce and data key each time
    assert hmac_hex(b"key", "a") == hmac_hex(b"key", "a") != hmac_hex(b"key2", "a")


def test_cursor_roundtrip() -> None:
    assert decode_cursor(encode_cursor({"a": 1})) == {"a": 1}
    assert decode_cursor(None) is None


def _app() -> FastAPI:
    app = create_app("t", "0")

    class Body(BaseModel):
        amount: MoneyModel

    @app.get("/missing")
    async def missing() -> None:
        raise NotFound()

    @app.get("/funds")
    async def funds() -> None:
        raise InsufficientFunds()

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internals")

    @app.post("/pay")
    async def pay(body: Body) -> dict[str, int]:
        return {"amount": body.amount.amount_minor}

    return app


def test_problem_json_mapping() -> None:
    client = TestClient(_app(), raise_server_exceptions=False)
    r = client.get("/missing", headers={"x-trace-id": "abc"})
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "NOT_FOUND"
    assert r.json()["trace_id"] == "abc"
    assert client.get("/funds").json()["code"] == "INSUFFICIENT_FUNDS"
    boom = client.get("/boom")
    assert boom.status_code == 500
    assert "secret internals" not in boom.text


@pytest.mark.ac("UC04-AC9")
def test_float_money_rejected_with_422() -> None:
    client = TestClient(_app())
    r = client.post("/pay", json={"amount": {"amount_minor": 100.5, "currency": "INR"}})
    assert r.status_code == 422
    assert r.json()["code"] == "VALIDATION_FAILED"
    ok = client.post("/pay", json={"amount": {"amount_minor": 100, "currency": "INR"}})
    assert ok.json() == {"amount": 100}


def test_health_and_metrics() -> None:
    client = TestClient(_app())
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").status_code == 200
    assert "http_requests_total" in client.get("/metrics").text


def test_metrics_label_included_router_routes_by_template() -> None:
    """Dashboards and alerts select routes by template (e.g. the transfer-confirm p95 alert)."""
    from fastapi import APIRouter

    router = APIRouter()

    @router.post("/v1/things/{thing_id}/confirm")
    async def confirm(thing_id: str) -> dict[str, str]:
        return {"id": thing_id}

    app = create_app("svc", "0", {})
    app.include_router(router)
    client = TestClient(app)
    assert client.post("/v1/things/abc/confirm").status_code == 200
    text = client.get("/metrics").text
    assert 'route="/v1/things/{thing_id}/confirm"' in text
    assert "/v1/things/abc" not in text  # raw paths (ids) never become labels
