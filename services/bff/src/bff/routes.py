"""Allow-list of browser-callable API routes (SPEC 11.1). Anything not listed is 404.

Each route names the roles allowed at the BFF (the owning service checks again), the upstream
service and path, and the rate limits applied per session.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bff import ratelimit as rl
from bff.ratelimit import Limit

C = ("CUSTOMER",)
ANALYST = ("FRAUD_ANALYST", "FRAUD_SUPERVISOR")
SUPERVISOR = ("FRAUD_SUPERVISOR",)
FRAUD_READ = ("FRAUD_ANALYST", "FRAUD_SUPERVISOR", "COMPLIANCE_OFFICER")
DATA = ("DATA_ANALYST",)
AUDIT = ("COMPLIANCE_OFFICER", "FRAUD_SUPERVISOR")
STAFF_ANY = ("FRAUD_ANALYST", "FRAUD_SUPERVISOR", "DATA_ANALYST", "COMPLIANCE_OFFICER")

PAYMENTS, RISK, INTEL = "payments_core", "risk_engine", "intelligence"
ID = r"(?P<id>[0-9a-fA-F-]{36})"


@dataclass(frozen=True)
class Route:
    method: str
    pattern: str  # regex over the path after `/api`
    roles: tuple[str, ...]
    service: str
    upstream: str  # format string with named groups, e.g. "/v1/accounts/{id}"
    limits: tuple[Limit, ...] = ()
    stream: bool = False  # SSE response
    regex: re.Pattern[str] = field(init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "regex", re.compile(f"^{self.pattern}$"))

    @property
    def mutation(self) -> bool:
        return self.method not in ("GET", "HEAD")


R = Route
ROUTES: tuple[Route, ...] = (
    # --- customer: accounts & transactions
    R("GET", "/accounts", C, PAYMENTS, "/v1/accounts"),
    R("GET", f"/accounts/{ID}/transactions", C, PAYMENTS, "/v1/accounts/{id}/transactions"),
    R(
        "GET",
        f"/accounts/{ID}/transactions/export.csv",
        C,
        PAYMENTS,
        "/v1/accounts/{id}/transactions/export.csv",
    ),
    # --- payees
    R("GET", "/payees", C, PAYMENTS, "/v1/payees"),
    R("POST", "/payees", C, PAYMENTS, "/v1/payees", (rl.PAYEE_ADD,)),
    R("POST", "/payees/name-check", C, PAYMENTS, "/v1/payees/name-check", (rl.NAME_CHECK,)),
    R("POST", f"/payees/{ID}/confirm", C, PAYMENTS, "/v1/payees/{id}/confirm"),
    R("POST", f"/payees/{ID}/otp/resend", C, PAYMENTS, "/v1/payees/{id}/otp/resend"),
    R("DELETE", f"/payees/{ID}", C, PAYMENTS, "/v1/payees/{id}"),
    # --- transfers
    R("POST", "/transfers", C, PAYMENTS, "/v1/transfers", (rl.TRANSFER_CREATE,)),
    R("GET", "/transfers", C, PAYMENTS, "/v1/transfers"),
    R("GET", "/transfers/questions", C, PAYMENTS, "/v1/transfers/questions"),
    R("GET", f"/transfers/{ID}", C, PAYMENTS, "/v1/transfers/{id}"),
    R("POST", f"/transfers/{ID}/questionnaire", C, PAYMENTS, "/v1/transfers/{id}/questionnaire"),
    R("POST", f"/transfers/{ID}/otp/resend", C, PAYMENTS, "/v1/transfers/{id}/otp/resend"),
    R(
        "POST",
        f"/transfers/{ID}/confirm",
        C,
        PAYMENTS,
        "/v1/transfers/{id}/confirm",
        (rl.TRANSFER_CONFIRM,),
    ),
    R("POST", f"/transfers/{ID}/cancel", C, PAYMENTS, "/v1/transfers/{id}/cancel"),
    R("GET", f"/transfers/{ID}/events", C, PAYMENTS, "/v1/transfers/{id}/events", stream=True),
    # --- alerts, security, notifications
    R("GET", "/alerts", C, PAYMENTS, "/v1/alerts"),
    R("POST", f"/alerts/{ID}/respond", C, PAYMENTS, "/v1/alerts/{id}/respond"),
    R("POST", "/security/freeze", C, PAYMENTS, "/v1/security/freeze"),
    R("GET", "/security/events", C, PAYMENTS, "/v1/security/events"),
    R("GET", "/notifications", C, PAYMENTS, "/v1/notifications"),
    R("POST", f"/notifications/{ID}/read", C, PAYMENTS, "/v1/notifications/{id}/read"),
    R("GET", "/dev/otp-inbox", C, PAYMENTS, "/v1/dev/otp-inbox"),
    # --- insights, products, loans, risk profile, recommendations
    R("GET", "/insights/summary", C, INTEL, "/v1/insights/summary"),
    R("GET", "/insights/spending", C, INTEL, "/v1/insights/spending"),
    R("GET", "/recommendations", C, INTEL, "/v1/recommendations"),
    R("POST", f"/recommendations/{ID}/feedback", C, INTEL, "/v1/recommendations/{id}/feedback"),
    R("GET", "/products", C, INTEL, "/v1/products"),
    R("GET", r"/products/(?P<pid>[A-Za-z0-9-]{2,40})", C, INTEL, "/v1/products/{pid}"),
    R("POST", "/loans/emi", C, INTEL, "/v1/loans/emi"),
    R("POST", "/loans/eligibility", C, INTEL, "/v1/loans/eligibility"),
    R("POST", "/loans/applications", C, INTEL, "/v1/loans/applications"),
    R("GET", "/loans/applications", C, INTEL, "/v1/loans/applications"),
    R("GET", "/risk-profile/questionnaire", C, INTEL, "/v1/risk-profile/questionnaire"),
    R("POST", "/risk-profile", C, INTEL, "/v1/risk-profile"),
    R("GET", "/risk-profile", C, INTEL, "/v1/risk-profile"),
    R("GET", "/investments/allocation", C, INTEL, "/v1/investments/allocation"),
    # --- assistant
    R("POST", "/assistant/conversations", C, INTEL, "/v1/assistant/conversations"),
    R("GET", "/assistant/conversations", C, INTEL, "/v1/assistant/conversations"),
    R("GET", f"/assistant/conversations/{ID}", C, INTEL, "/v1/assistant/conversations/{id}"),
    R("DELETE", f"/assistant/conversations/{ID}", C, INTEL, "/v1/assistant/conversations/{id}"),
    R(
        "POST",
        f"/assistant/conversations/{ID}/messages",
        C,
        INTEL,
        "/v1/assistant/conversations/{id}/messages",
        (rl.ASSISTANT_MINUTE, rl.ASSISTANT_DAY),
        stream=True,
    ),
    R(
        "POST",
        f"/assistant/messages/{ID}/feedback",
        C,
        INTEL,
        "/v1/assistant/messages/{id}/feedback",
    ),
    # --- consent & privacy & analytics collection
    R("GET", "/consents", C, INTEL, "/v1/consents"),
    R("PUT", "/consents", C, INTEL, "/v1/consents"),
    R("POST", "/privacy/export", C, INTEL, "/v1/privacy/export"),
    R("POST", "/collect", C, INTEL, "/v1/collect", (rl.COLLECT,)),
    # --- staff: fraud operations
    R("GET", "/ops/fraud/overview", FRAUD_READ, PAYMENTS, "/v1/ops/fraud/overview"),
    R("GET", "/ops/alerts", ANALYST, PAYMENTS, "/v1/ops/alerts"),
    R("POST", f"/ops/alerts/{ID}/assign", ANALYST, PAYMENTS, "/v1/ops/alerts/{id}/assign"),
    R("GET", f"/ops/cases/{ID}", FRAUD_READ, PAYMENTS, "/v1/ops/cases/{id}"),
    R("POST", f"/ops/cases/{ID}/notes", ANALYST, PAYMENTS, "/v1/ops/cases/{id}/notes"),
    R("POST", f"/ops/cases/{ID}/actions", ANALYST, PAYMENTS, "/v1/ops/cases/{id}/actions"),
    R("POST", f"/ops/cases/{ID}/close", ANALYST, PAYMENTS, "/v1/ops/cases/{id}/close"),
    R("POST", f"/ops/cases/{ID}/reassign", SUPERVISOR, PAYMENTS, "/v1/ops/cases/{id}/reassign"),
    R("GET", "/ops/approvals", SUPERVISOR, PAYMENTS, "/v1/ops/approvals"),
    R(
        "POST",
        f"/ops/approvals/{ID}/approve",
        SUPERVISOR,
        PAYMENTS,
        "/v1/ops/approvals/{id}/approve",
    ),
    R("POST", f"/ops/approvals/{ID}/reject", SUPERVISOR, PAYMENTS, "/v1/ops/approvals/{id}/reject"),
    R(
        "POST",
        f"/ops/customers/{ID}/reveal",
        FRAUD_READ,
        PAYMENTS,
        "/v1/ops/customers/{id}/reveal",
        (rl.STAFF_REVEAL,),
    ),
    # --- staff: rules & models (risk engine)
    R("GET", "/ops/rules", FRAUD_READ, RISK, "/v1/rules"),
    R("POST", "/ops/rules", ANALYST, RISK, "/v1/rules"),
    R("POST", f"/ops/rules/{ID}/backtest", ANALYST, RISK, "/v1/rules/{id}/backtest"),
    R("POST", f"/ops/rules/{ID}/submit", ANALYST, RISK, "/v1/rules/{id}/submit"),
    R("POST", "/ops/rulesets/rollback", SUPERVISOR, RISK, "/v1/rulesets/rollback"),
    R("GET", "/ops/rulesets", FRAUD_READ, RISK, "/v1/rulesets"),
    R("GET", "/ops/models", FRAUD_READ, RISK, "/v1/models"),
    R(
        "POST",
        r"/ops/models/(?P<version>[A-Za-z0-9._-]{1,40})/promote",
        SUPERVISOR,
        RISK,
        "/v1/models/{version}/promote",
    ),
    R("GET", f"/ops/assessments/{ID}/explain", FRAUD_READ, RISK, "/v1/assessments/{id}/explain"),
    R("POST", f"/ops/rules/{ID}/retire", ANALYST, RISK, "/v1/rules/{id}/retire"),
    R("GET", "/ops/risk/approvals", FRAUD_READ, RISK, "/v1/approvals"),
    R("POST", f"/ops/risk/approvals/{ID}/approve", SUPERVISOR, RISK, "/v1/approvals/{id}/approve"),
    R("POST", f"/ops/risk/approvals/{ID}/reject", SUPERVISOR, RISK, "/v1/approvals/{id}/reject"),
    R(
        "POST",
        r"/ops/models/(?P<version>[A-Za-z0-9._-]{1,40})/deploy-challenger",
        SUPERVISOR,
        RISK,
        "/v1/models/{version}/deploy-challenger",
    ),
    R("GET", "/ops/drift", FRAUD_READ, RISK, "/v1/drift/latest"),
    # --- staff: analytics
    R("GET", r"/ops/analytics/(?P<name>[a-z0-9-]{2,40})", DATA, INTEL, "/v1/analytics/{name}"),
    R("GET", "/ops/recommendations/performance", DATA, INTEL, "/v1/analytics/recommendations"),
    R("GET", "/ops/assistant/analytics", DATA, INTEL, "/v1/analytics/assistant"),
    R("GET", "/ops/assistant/conversations", DATA, INTEL, "/v1/analytics/assistant/conversations"),
    # --- staff: audit
    R("GET", "/ops/audit", AUDIT, PAYMENTS, "/v1/ops/audit"),
    R("POST", "/ops/audit/verify", AUDIT, PAYMENTS, "/v1/ops/audit/verify"),
    R(
        "GET",
        "/ops/audit/export.csv",
        ("COMPLIANCE_OFFICER",),
        PAYMENTS,
        "/v1/ops/audit/export.csv",
    ),
)


def match(method: str, path: str) -> tuple[Route, dict[str, str]] | None:
    """Find the route for `method path`; returns (route, path params)."""
    for route in ROUTES:
        if route.method != method:
            continue
        m = route.regex.match(path)
        if m:
            return route, m.groupdict()
    return None


def path_exists(path: str) -> bool:
    return any(r.regex.match(path) for r in ROUTES)
