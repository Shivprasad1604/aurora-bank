"""SPEC 5.3: every BFF endpoint × every role — allowed roles reach the upstream, others get 403,
anonymous callers get 401. Services repeat the role check (see each service's API tests)."""

import re

import pytest
from bff.routes import ROUTES, Route

ALL_ROLES = ("CUSTOMER", "FRAUD_ANALYST", "FRAUD_SUPERVISOR", "DATA_ANALYST", "COMPLIANCE_OFFICER")
SAMPLES = {
    "id": "0198a3b4-1111-7222-8333-444455556666",
    "pid": "LN-PERSONAL",
    "version": "v3",
    "name": "segments",
}


def concrete(route: Route) -> str:
    path = re.sub(r"\(\?P<(\w+)>[^)]*\)", lambda m: SAMPLES[m.group(1)], route.pattern)
    return "/api" + path.replace("\\", "")


async def _call(h, route: Route, csrf: str | None):
    headers = {"Idempotency-Key": "authz-matrix-key"}
    if csrf:
        headers["X-CSRF-Token"] = csrf
    kwargs = {"json": {}} if route.method in ("POST", "PUT") else {}
    return await h.client.request(route.method, concrete(route), headers=headers, **kwargs)


@pytest.mark.parametrize("role", ALL_ROLES)
async def test_role_matrix(harness, echo, role: str) -> None:
    for host in ("pc", "re", "in"):
        harness.router.route(host=host).mock(side_effect=echo)
    await harness.login(roles=(role,), username=f"{role.lower()}.user")
    csrf = await harness.csrf()
    mismatches = []
    for route in ROUTES:
        r = await _call(harness, route, csrf)
        expected = 200 if role in route.roles else 403
        if r.status_code != expected:
            mismatches.append(f"{route.method} {route.pattern}: {r.status_code} != {expected}")
    assert not mismatches, "\n".join(mismatches)


async def test_anonymous_is_401_everywhere(harness) -> None:
    bad = [
        f"{r.method} {r.pattern}"
        for r in ROUTES
        if (await _call(harness, r, None)).status_code != 401
    ]
    assert not bad, bad


async def test_mutations_require_csrf_for_every_role(harness, echo) -> None:
    for host in ("pc", "re", "in"):
        harness.router.route(host=host).mock(side_effect=echo)
    await harness.login(roles=ALL_ROLES)
    bad = [
        f"{r.method} {r.pattern}"
        for r in ROUTES
        if r.mutation and (await _call(harness, r, None)).status_code != 403
    ]
    assert not bad, bad
