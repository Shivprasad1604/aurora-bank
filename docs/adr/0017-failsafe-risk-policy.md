# ADR 0017 — Fail-safe policy when the risk engine is unavailable

- **Status:** Accepted
- **Date:** 2026-11-03

## Context
A payment must not be waved through just because the risk engine is down or slow, and customers should not be locked out of every payment either. The engine is called inside the payment request, so it needs a hard time limit.

## Decision
- **Limit:** 150 ms timeout, plus a circuit breaker (opens after 5 failures in 30 s, half-opens after 15 s).
- **On any failure** (timeout, error, open breaker) `payments_core` applies a local policy and records `decision_source = FAILSAFE`, reason `ENGINE_UNAVAILABLE`, and the metric `risk_failsafe_decisions_total`:
  - **Transfers between the customer's own accounts:** ALLOW. The money stays with them (ADR 0004 #5).
  - **Payee older than 30 days and amount ≤ ₹10,000:** ALLOW, then **scored after the fact** by the risk worker so the decision still gets an assessment.
  - **Amount ≤ ₹1,00,000:** STEP_UP (questionnaire and OTP).
  - **Anything larger:** HOLD for analyst review.
- **Never fails open on money:** no path allows a large or unfamiliar payment.
- The alert `RiskFailsafeHigh` fires when more than 1% of decisions use the policy for 5 minutes, and its [runbook](../ops/runbooks/risk-failsafe.md) explains the recovery.
- Verified by the live test (UC09-AC3) and the scripted outage test in `tests/resilience`.

## Consequences
- During an outage customers see more step-ups and the analyst queue grows.
- The thresholds are policy numbers to be agreed with fraud operations; they live in one function (`failsafe_decision`) and are covered by tests.
