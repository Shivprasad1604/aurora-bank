# CLAUDE.md — Engineering rules for PBIP

Read this file and the relevant sections of `docs/SPEC.md` at the start of every session. `docs/SPEC.md` defines scope; `docs/PROGRESS.md` records status.

## Project in one paragraph
PBIP is a simulated retail-banking platform under the fictional brand "Aurora Bank". It covers payments and real-time fraud prevention (UC-04, 05, 09, 10, with a full-depth fraud engine), customer intelligence and an AI assistant (UC-08, 11, 12, incl. loans UC-06 and investments UC-07), and dashboards for customers and bank staff. Backend: Python 3.12 / FastAPI, as 3 services (`payments_core` modular monolith, `risk_engine`, `intelligence`) plus a `bff`. Events: transactional outbox → Redis Streams. Front end: one React + TypeScript app with a customer area (`/app`) and a staff area (`/ops`). Built in 10 phases (SPEC Section 27).

## How to work
- Work only on the current phase. Write the plan into `docs/PROGRESS.md` before coding; record results after.
- Contracts first: update `contracts/openapi/*.yaml` or `contracts/events/*.json` before changing an API or event; regenerate the TS client.
- Every change ships with tests. Tag AC tests: `@pytest.mark.ac("UC04-AC1")`; Playwright titles start with `[UC04-AC1]`.
- Before saying anything is done, run `make lint typecheck test` plus phase-specific checks, and fix until green.
- Never skip, xfail, delete or weaken a test to get green. If blocked, record it under "Blocked / deferred" in `docs/PROGRESS.md` and tell the human.
- Small Conventional Commits. Never commit secrets, `.env`, generated data or model binaries.
- Spec silent → decide like a bank architect, write an ADR (`docs/adr/NNNN-title.md`), continue. Spec contradictory → ask.
- Stop at the end of each phase and wait for the human. Do not start Stretch items unless asked.

## Non-negotiable rules
1. **Money:** integer minor units (paise) + ISO currency via `pbip_common.money.Money`. No float for money in Python, SQL, TypeScript or JSON. `ROUND_HALF_EVEN` only at defined boundaries.
2. **Ledger:** balances change only through `LedgerService.post` / `HoldService` inside a DB transaction. Journals and entries are insert-only and must balance. Lock balance rows in ascending id order.
3. **Idempotency:** money movement, payee adds and case actions require `Idempotency-Key`.
4. **Authorization:** role check in the BFF and again in the service; every query scoped to the caller; other people's objects return 404. Maker-checker (maker ≠ checker) for rule activation/rollback, model promotion and high-value case closure.
5. **No tokens in the browser.** BFF sessions; cookie `__Host-aurora_sid` `HttpOnly; Secure; SameSite=Strict`; CSRF header on every mutation.
6. **PII:** encrypted at rest (account numbers, contact data), masked in logs and staff UIs, redacted before any LLM call, never in clickstream.
7. **Events:** only via the transactional outbox → Redis Streams; consumers idempotent (`processed_events`), `XACK` after success, DLQ after 5 failures.
8. **Layering:** `api → application → domain ← infrastructure`; domain is pure Python. payments_core modules talk only through each module's `service.py`. Enforced by import-linter.
9. **Fraud engine:** decisions are reproducible (feature snapshot + model and ruleset versions stored); the shadow model never affects decisions; on any risk-engine failure apply the fail-safe policy (SPEC 13.5). Never fail open on money.
10. **Assistant is read-only:** the customer id comes from the session principal, never from model arguments; no write tools; every number in an answer must be grounded in tool results.
11. **Synthetic data only; fictional brand only** ("Aurora Bank" / "Aurora Ops").
12. **Time:** store and transmit UTC, display IST, use the injectable `Clock` in code and tests.

## Code style
- Python: ruff (lint + format, line length 100), `mypy --strict`, full type hints, Pydantic v2 with `extra="forbid"` and strict money types at API boundaries, async SQLAlchemy 2.0, dependency injection via constructors and FastAPI `Depends` (no globals except settings).
- Errors: domain exceptions mapped centrally to RFC 9457 problem+json with a stable `code`; no stack traces to clients.
- Logging: structlog JSON with `trace_id`; no `print`.
- TypeScript: strict, no `any`, generated API client only, React Hook Form + Zod, TanStack Query, components from `packages/ui`, accessible by default.
- Comments explain why, not what. Public functions have docstrings.

## Key commands (create them in the phase that needs them)
```
make up / up-all / down / logs
make seed            # generate data, load, train fraud model, index KB, compute profiles + recommendations
make lint            # ruff, import-linter, eslint, prettier, spectral
make typecheck       # mypy --strict, tsc --noEmit
make test            # unit + property + integration + API (Python and TS)
make e2e             # Playwright
make load            # k6
make security        # semgrep, bandit, pip-audit, pnpm audit, gitleaks, trivy, authz/IDOR suites
make train-fraud | train-segments | eval-reco | eval-assistant | index-kb
make ac-report       # AC traceability
make demo-reset | demo-ato | demo-scam
```

## Ports (local)
web (nginx) 8000 · bff 8080 · payments_core 8001 · risk_engine 8002 · intelligence 8003 · Vite dev 5173 · Keycloak 8081 · Postgres 5432 · Redis 6379 · Mailpit 8025 · MLflow 5000 · Grafana 3000 · Prometheus 9090.

## Definition of Done (every story)
ACs automated and green · self-reviewed against the PR template · coverage not reduced · no new high/critical findings · contracts and docs updated · audit events for state changes · metrics and logs added · works via `make up`.
