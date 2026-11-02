"""UC09-AC3: risk-engine timeout or open circuit → fail-safe decision tagged ENGINE_UNAVAILABLE."""

import asyncio
import uuid

import httpx
import pytest
import respx
from payments_core.domain.risk import RiskBand, RiskRequest
from payments_core.infrastructure.risk_client import CircuitBreaker, HttpRiskClient

URL = "http://risk/v1/score"


def req(amount: int = 5_000_00, age_h: float | None = 2.0) -> RiskRequest:
    return RiskRequest(
        uuid.uuid4(),
        uuid.uuid4(),
        amount,
        "EXTERNAL",
        uuid.uuid4(),
        uuid.uuid4(),
        age_h,
        "d",
        "Pune",
        None,
    )


async def token() -> str:
    return "t"


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


def ok(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "assessment_id": str(uuid.uuid4()),
            "score": 120,
            "band": "ALLOW",
            "reasons": [],
            "model_version": None,
            "ruleset_version": 1,
        },
    )


@pytest.mark.ac("UC09-AC3")
async def test_timeout_applies_failsafe() -> None:
    async def slow(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.5)
        return ok(_)

    # The timeout cancels the call mid-flight, so respx never records it as "called".
    with respx.mock(assert_all_called=False) as router:
        router.post(URL).mock(side_effect=slow)
        async with httpx.AsyncClient() as http:
            client = HttpRiskClient("http://risk", http, token, timeout_ms=150)
            d = await client.score(req())
    assert d.decision_source == "FAILSAFE"
    assert d.band is RiskBand.STEP_UP  # ≤ ₹1,00,000 to a new payee
    assert d.reasons[0]["code"] == "ENGINE_UNAVAILABLE"


@pytest.mark.ac("UC09-AC3")
async def test_circuit_opens_after_5_failures_then_half_opens() -> None:
    clock = Clock()
    breaker = CircuitBreaker(now=clock)
    with respx.mock() as router:
        route = router.post(URL).mock(return_value=httpx.Response(503))
        async with httpx.AsyncClient() as http:
            client = HttpRiskClient("http://risk", http, token, breaker=breaker)
            for _ in range(5):
                assert (await client.score(req())).decision_source == "FAILSAFE"
            assert breaker.state == "open" and route.call_count == 5
            big = await client.score(req(amount=1_50_000_00))
            assert route.call_count == 5  # open circuit: no call at all
            assert big.band is RiskBand.HOLD and big.reasons[0]["code"] == "ENGINE_UNAVAILABLE"
            small_old_payee = await client.score(req(amount=5_000_00, age_h=40 * 24))
            assert small_old_payee.band is RiskBand.ALLOW
            clock.t = 16
            assert breaker.state == "half_open"
            route.mock(side_effect=ok)
            d = await client.score(req())
            assert d.decision_source == "ENGINE" and breaker.state == "closed"


async def test_failures_outside_window_do_not_open() -> None:
    clock = Clock()
    breaker = CircuitBreaker(now=clock)
    for i in range(10):
        clock.t = i * 10.0  # one failure every 10 s → never 5 within 30 s
        breaker.failure()
    assert breaker.state == "closed"


async def test_failed_probe_reopens() -> None:
    clock = Clock()
    breaker = CircuitBreaker(now=clock)
    for _ in range(5):
        breaker.failure()
    clock.t = 15
    assert breaker.allow() and not breaker.allow()  # a single probe
    breaker.failure()
    assert breaker.state == "open"
