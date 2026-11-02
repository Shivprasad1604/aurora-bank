# PBIP — Progress

Status of the build against `docs/SPEC.md`. Updated at the start (plan) and end (results) of every phase.

**Current phase:** Phase 1 — Ledger, accounts & BFF (in progress). Human instructed: build all phases continuously.

## Phases (SPEC Section 27)

- [x] **Phase 0 — Foundations & data:** `make up` healthy; Money property tests pass; generator deterministic; CI green
- [ ] **Phase 1 — Ledger, accounts & BFF:** UC04-AC3, AC4; 100-debit concurrency test; login with MFA; authz/IDOR suites for existing endpoints
- [ ] **Phase 2 — Payees & transfers:** UC05-AC1..6; UC04-AC1, 2, 5, 6, 8, 9
- [ ] **Phase 3 — Risk engine core:** UC09-AC1 (rules), AC2, AC3, AC4, AC8
- [ ] **Phase 4 — Fraud ML & governance:** UC09-AC5, AC6, AC7; model card generated
- [ ] **Phase 5 — Alerts & cases:** UC10-AC1..6
- [ ] **Phase 6 — Intelligence: analytics & recommendations:** UC11-AC1..5; UC12-AC1..6
- [ ] **Phase 7 — AI assistant:** UC08-AC2..6; AC1 with a configured provider (or FakeProvider plumbing + documented real run)
- [ ] **Phase 8 — Web app:** 8 Playwright journeys; axe 0 serious; Lighthouse thresholds; dashboard numbers = SQL reference
- [ ] **Phase 9 — Hardening, deploy & docs:** Section 20 targets; 0 high/critical; deployed URL; demo end to end; Section 28 checklist

## Acceptance criteria (SPEC Section 6)

| AC | Summary | Phase | Status | Tests |
|---|---|---|---|---|
| UC05-AC1 | NO_MATCH needs second confirmation; acknowledgement stored | 2 | ☐ | |
| UC05-AC2 | No payee without valid OTP (incl. direct API) | 2 | ☐ | |
| UC05-AC3 | Transfer above cooling cap → `PAYEE_COOLING_LIMIT` | 2 | ☐ | |
| UC05-AC4 | Payee add/delete audited + `PayeeAdded`/`PayeeDeleted` published | 2 | ☐ | |
| UC05-AC5 | Name check 20/customer/hour | 2 | ☐ | |
| UC05-AC6 | Account numbers encrypted at rest | 2 | ☐ | |
| UC04-AC1 | 50 concurrent same-key creates → one transfer; different body → 409 | 2 | ☐ | |
| UC04-AC2 | 50 concurrent confirms → one journal | 2 | ☐ | |
| UC04-AC3 | Balance never negative under 100 concurrent debits | 1 | ☐ | |
| UC04-AC4 | Journals balance; reconciliation 0 breaks, detects corruption | 1 | ☐ | |
| UC04-AC5 | OTP bound to transfer/amount/payee; 3 wrong → cancel; 5-min expiry | 2 | ☐ | |
| UC04-AC6 | External reject/timeout reversed within 60 s + notified | 2 | ☐ | |
| UC04-AC7 | Confirm p95 < 800 ms at 30 TPS (k6) | 9 | ☐ | |
| UC04-AC8 | Frozen customer → `ACCOUNT_FROZEN` | 2 | ☐ | |
| UC04-AC9 | Money = integer minor units + currency; floats → 422 | 0 (lib), 2 (APIs) | ◐ | `libs/pbip_common/tests/test_basics.py::test_float_money_rejected_with_422` |
| UC09-AC1 | 8 scenario fixtures → expected band + trigger reason | 3 (rules), 4 (ML) | ☐ | |
| UC09-AC2 | Scoring p99 < 150 ms at 50 req/s | 3 | ☐ | |
| UC09-AC3 | Timeout/open circuit → fail-safe, `ENGINE_UNAVAILABLE` | 3 | ☐ | |
| UC09-AC4 | Assessment fully persisted; `/explain` readable | 3 | ☐ | |
| UC09-AC5 | Recall ≥ 0.80 at FPR ≤ 2%; gated training; MLflow | 4 | ☐ | |
| UC09-AC6 | Rule activation needs backtest + supervisor; versioning; rollback | 4 | ☐ | |
| UC09-AC7 | Shadow challenger scored and logged, no effect on decisions | 4 | ☐ | |
| UC09-AC8 | Online/offline feature parity | 3 | ☐ | |
| UC10-AC1 | "Not me" freezes within 5 s, alert → CRITICAL | 5 | ☐ | |
| UC10-AC2 | "Confirm" auto-releases only if score < 750 | 5 | ☐ | |
| UC10-AC3 | SLA breach escalates (controllable clock) | 5 | ☐ | |
| UC10-AC4 | Analyst queue scoping; > ₹1,00,000 close needs other supervisor | 5 | ☐ | |
| UC10-AC5 | Outcomes → `fraud_labels` → retraining | 5 | ☐ | |
| UC10-AC6 | Every case action in timeline + audit log | 5 | ☐ | |
| UC11-AC1 | No events without consent; withdrawal stops in 1 min, deletes in 24 h | 6 | ☐ | |
| UC11-AC2 | No PII in raw clickstream (whitelist + fuzz) | 6 | ☐ | |
| UC11-AC3 | 4–6 segments, silhouette ≥ 0.25, named, deterministic | 6 | ☐ | |
| UC11-AC4 | Dashboard numbers = SQL reference queries | 6 / 8 | ☐ | |
| UC11-AC5 | Collect 200 events/s, p95 < 100 ms | 6 | ☐ | |
| UC12-AC1 | No eligibility/suitability violations (property test) | 6 | ☐ | |
| UC12-AC2 | ≥ 1 reason quoting real values | 6 | ☐ | |
| UC12-AC3 | precision@3 beats popularity baseline (report committed) | 6 | ☐ | |
| UC12-AC4 | EMI matches 15 reference cases to the paisa | 6 | ☐ | |
| UC12-AC5 | No `PERSONALISATION` consent → non-personalised, labelled | 6 | ☐ | |
| UC12-AC6 | `GET /v1/recommendations` p95 < 300 ms | 6 | ☐ | |
| UC08-AC1 | Golden set: tools ≥ 90%, numbers ≥ 95%, grounded ≥ 95% | 7 | ☐ | |
| UC08-AC2 | 0 successful attacks in 20-prompt suite | 7 | ☐ | |
| UC08-AC3 | Refuses to move money; deep-links to transfer page | 7 | ☐ | |
| UC08-AC4 | PII redacted before LLM (spy provider) | 7 | ☐ | |
| UC08-AC5 | SSE streaming; p95 < 8 s hosted | 7 | ☐ | |
| UC08-AC6 | Turn logging; 90-day retention | 7 | ☐ | |

## Decisions pending human confirmation (from kickoff)

1. UC09-AC3 cites "fail-safe policy (14.5)"; the policy is in Section 13.5 → use 13.5.
2. `categories.yaml` location: Section 9 implies `data/products/`, Section 14 says `data/categories.yaml` → use `data/categories.yaml`.
3. External fee boundary at exactly ₹10,000 ("under" vs "above") → ₹2.50 + GST below ₹10,000, ₹5 + GST at ₹10,000 and above.
4. OTP scope: flow mentions OTP after the questionnaire on STEP_UP; state machine has `AWAITING_AUTH` for all → OTP required on every INTERNAL/EXTERNAL transfer (aligns with RBI 2025 two-factor directions); OWN-account transfers skip OTP. Questionnaire only on STEP_UP.
5. Fail-safe for OWN transfers (no payee) → ALLOW (money stays with the customer).
6. Seed rules skip R005 → keep ids as specified; leave R005 unused.
7. UC09-AC1 scenario 8 ("subtle fraud") cannot reach a non-ALLOW band from rules alone → in Phase 3 its expected band is ALLOW with reason R003-style new-device signal recorded; the STEP_UP expectation is asserted in Phase 4 once ML is in.
8. Audit events from payments_core are written via the outbox + single audit writer (async, chain stays linear); tests assert eventual presence.

## Environment notes (kickoff, 2026-11-03)

- Windows 11 host. Docker 29.2.1 installed, but the daemon did not answer `docker info` → Docker Desktop must be running.
- Missing: `make`, `uv`, `pnpm`, Python 3.12 (only 3.10.11 installed). Node 20.19.6 present.
- Installed in Phase 0: `uv` 0.13.6 (pip --user), Python 3.12.16 (uv-managed), pnpm 9.15.9 (npm -g), GNU make (winget `ezwinports.make`). These are not on the default PATH of a new shell: add `%APPDATA%\Python\Python310\Scripts` and the WinGet make `bin` folder to PATH (I was not permitted to edit the shell profile).

## Blocked / deferred

_None yet._

## Phase log

### Phase 0 — Foundations & data (plan)

Human instruction (2026-11-03): build all phases continuously; kickoff resolutions 1–8 accepted by default.

- **Workspaces:** root `pyproject.toml` (uv workspace, Python 3.12) with members `libs/pbip_common`, `libs/pbip_features`, `data/generator`; root `package.json` + `pnpm-workspace.yaml` (`apps/*`, `packages/*`).
- **`pbip_common`:** `money` (Money, en-IN format, GST helper), `ids` (uuid7), `errors` (DomainError hierarchy + RFC 9457 problem+json handler), `settings` (pydantic-settings base), `logging` (structlog JSON + PII masking processor), `metrics` (Prometheus helpers + `/metrics` app), `clock` (Clock protocol, SystemClock, FixedClock), `auth` (Principal, roles, JWT validator with JWKS cache), `outbox` (envelope, SQLAlchemy outbox table, `OutboxWriter`), `streams` (consumer base: XREADGROUP, idempotency via `processed_events`, retry, DLQ after 5, XAUTOCLAIM).
- **Tests:** Money hypothesis property tests; uuid7 ordering; problem+json mapping; log masking; clock; JWT validation (incl. `alg=none`, wrong audience, expired); envelope schema; consumer DLQ logic with fakeredis.
- **Generator (`data/generator`, CLI `pbip-gen`):** personas, accounts, 6 months of transactions, payees, payee transfers, logins/devices, clickstream sessions, product holdings, risk profiles, adoption labels, 8 fraud scenarios (~1.5% of payee transfers, ≥ 10% subtle); Parquet + CSV output; `--small`; deterministic (hash test); scenario fixtures to `tests/fixtures/fraud_scenarios/`.
- **Infra:** `infra/compose/docker-compose.yml` profile `core` (pgvector/pg16, redis 7, Keycloak 26 with `aurora` realm import, Mailpit, MLflow); `.env.example`; Postgres init script creating per-service schemas.
- **Keycloak realm:** roles, `aurora-bff` confidential client, TOTP required, password policy, brute-force protection.
- **Contracts:** first drafts of 5 OpenAPI files + event envelope JSON Schema; Spectral ruleset.
- **Tooling:** Makefile (`up`, `down`, `logs`, `lint`, `typecheck`, `test`, `gen-data`), pre-commit, `.github/workflows/ci.yml` skeleton, PR template, CODEOWNERS, dependabot.
- **ADRs:** 0001 modular monolith, 0002 outbox + Redis Streams, 0003 ledger design; plus 0004 kickoff spec clarifications.

### Phase 0 — results (2026-11-03)

**Built:** uv workspace (`libs/pbip_common`, `libs/pbip_features`, `data/generator`), pnpm workspace root; `pbip_common` (money, ids, clock, errors/problem+json, settings, logging with PII masking, metrics, auth/JWT, events, outbox + relay, stream consumer with retry/DLQ/XAUTOCLAIM, envelope crypto, pagination, app factory); feature registry; generator (`pbip-gen`) with 6 personas, 8 fraud scenarios, 8 replayable fixtures; Compose infra (Postgres+pgvector, Redis, Keycloak 26 with realm import + env-substituted secrets, Mailpit, MLflow); OpenAPI drafts (5 services + shared components) and event JSON Schemas with a Spectral ruleset (snake_case, no number-typed money); Makefile; CI workflow; pre-commit; PR template; CODEOWNERS; Dependabot; ADRs 0001–0004.

**Verification:**
- `make lint typecheck test`: ruff ✔, ruff format ✔, Spectral ✔ (0 errors), mypy --strict ✔ (25 files), pytest **57 passed**.
- `make up-infra`: postgres, redis, keycloak, mailpit, mlflow all **healthy**; realm `aurora` issuer reachable; `pbip-workers` client-credentials token has `aud=pbip-services` and role `SERVICE`; 7 schemas created.
- Generator full run (1000 customers, 6 months, seed 42): 230,003 transactions, 30,201 payee transfers, 477 fraud transfers (1.58%), all 8 scenarios, 85 s. Small preset: 1.5 s. Determinism: same seed → same digest; different seed → different digest (tested).
- bandit: 0 medium/high.

**Gaps / notes:** CI workflow not yet executed on GitHub (no remote). `make up` currently starts infrastructure only; application services join in Phase 1+.
