# PBIP — Progress

Status of the build against `docs/SPEC.md`. Updated at the start (plan) and end (results) of every phase.

**Current phase:** Phase 6 — Intelligence: analytics & recommendations (in progress). Human instructed: build all phases continuously.

## Phases (SPEC Section 27)

- [x] **Phase 0 — Foundations & data:** `make up` healthy; Money property tests pass; generator deterministic; CI green
- [x] **Phase 1 — Ledger, accounts & BFF:** UC04-AC3, AC4; 100-debit concurrency test; login with MFA; authz/IDOR suites for existing endpoints
- [x] **Phase 2 — Payees & transfers:** UC05-AC1..6; UC04-AC1, 2, 5, 6, 8, 9
- [x] **Phase 3 — Risk engine core:** UC09-AC1 (rules), AC2, AC3, AC4, AC8
- [x] **Phase 4 — Fraud ML & governance:** UC09-AC5, AC6, AC7; model card generated
- [x] **Phase 5 — Alerts & cases:** UC10-AC1..6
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
| UC04-AC3 | Balance never negative under 100 concurrent debits | 1 | ✅ | `test_ledger.py::test_100_concurrent_debits_never_negative`, `test_ledger_domain.py::test_balance_never_negative_property` |
| UC04-AC4 | Journals balance; reconciliation 0 breaks, detects corruption | 1 | ✅ | `test_reconciliation_audit.py::test_reconciliation_zero_breaks`, `::test_reconciliation_detects_corrupted_journal`, `::test_reconciliation_detects_balance_drift` |
| UC04-AC5 | OTP bound to transfer/amount/payee; 3 wrong → cancel; 5-min expiry | 2 | ☐ | |
| UC04-AC6 | External reject/timeout reversed within 60 s + notified | 2 | ☐ | |
| UC04-AC7 | Confirm p95 < 800 ms at 30 TPS (k6) | 9 | ☐ | |
| UC04-AC8 | Frozen customer → `ACCOUNT_FROZEN` | 2 | ☐ | |
| UC04-AC9 | Money = integer minor units + currency; floats → 422 | 0 (lib), 2 (APIs) | ✅ | `test_transfers.py::test_float_amount_rejected`, `test_basics.py::test_float_money_rejected_with_422` |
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

- **Known environment flake (Windows/Docker Desktop):** once in several full runs, `test_100_concurrent_debits_never_negative` hit `ConnectionResetError [WinError 64]` from Docker Desktop's port forwarding while ~100 DB connections opened at once. Passes 3/3 in isolation and on rerun; not an application defect. CI on Linux is not affected. Not skipped or weakened.
- **`pbip-risk-seed` takes ~7 min** (one Redis round trip per event). Batch/pipeline the replay in Phase 9.
- **Prometheus metrics are per gunicorn worker** — configure multiprocess mode in Phase 9 (observability).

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

### Phase 1 — Ledger, accounts & BFF (plan)

- **payments_core skeleton** (`services/payments_core`): layers `api → application → domain ← infrastructure`, composition root `bootstrap.py`; import-linter contracts (layers + domain purity) and an architecture test that cross-module imports in `application/` go only through `<module>/service.py`.
- **Migrations** (Alembic, migrator role): `customers_ref`, `customer_profile`, `accounts`, `ledger_accounts`, `balances` (CHECK non-negative for customer accounts), `journals`, `journal_entries` (deferred constraint trigger Σ DR = Σ CR), `holds`, `idempotency_records`, `notifications`, `outbox`, `processed_events`, `reconciliation_runs`, `audit.audit_events`; REVOKE UPDATE/DELETE on journals, entries and audit from `pbip_app`.
- **Ledger:** pure domain validation; `LedgerService.post` (locks balances ascending, checks funds, inserts journal + entries, updates balances, emits `TransactionPosted` via outbox); `HoldService.place/release/capture`.
- **Accounts:** list accounts with balances; transaction history (filters: date, text, category, amount, direction; cursor pagination); CSV export; categoriser shared via `pbip_common.categories`.
- **Outbox relay worker; audit writer** (single consumer of `audit.events`, hash chain, advisory lock) + verify endpoint; **reconciliation** (journals balanced, balances = Σ entries, stale holds) + run endpoint + scheduler.
- **Seed loader** (`pbip-seed`): Keycloak users (partial import with password + TOTP; Keycloak user id = customer id), customers/accounts/opening balances via `SEED_FUNDING` journals, history as posted journals (bulk COPY), `infra/keycloak/dev-credentials.md` (gitignored).
- **BFF** (`services/bff`): OIDC Authorization Code + PKCE, Redis sessions (`__Host-aurora_sid`, 15 min idle / 8 h absolute, rotation), CSRF header, Redis token-bucket rate limits, allow-listed role-checked `/api/*` proxy, security headers, `identity.logins` events (callback + Keycloak event poller for failures/password changes), device cookie.
- **Docker:** shared Python image, compose services `payments-core`, `payments-core-migrate`, `payments-worker`, `bff`.
- **Tests:** ledger domain unit + hypothesis; integration with testcontainers (UC04-AC3 100 concurrent debits; UC04-AC4 reconciliation zero breaks + detects corruption); audit chain tamper detection; API tests; authz matrix + IDOR for accounts/transactions/audit; BFF session/CSRF/rate-limit tests; live MFA login test against the stack.

### Phase 1 — results (2026-11-03)

**Built:** `services/payments_core` (layered modular monolith; import-linter contracts kept; architecture test for `service.py`-only cross-module calls), Alembic migration 0001 (ledger, accounts, customers, holds, idempotency, notifications, outbox, processed_events, reconciliation, audit; deferred Σ DR = Σ CR trigger; CHECK non-negative balances; app role cannot UPDATE/DELETE journals, entries or audit), `LedgerService`/`HoldService`, accounts + transaction history (filters, cursor pagination, CSV with formula-injection guard), outbox relay worker, single audit writer with hash chain + verification, reconciliation (journals, balances = Σ entries, negative balances, stale holds, settlement placeholder) + scheduler, seed loader (`make seed`: 1000 customers, 221k journals via COPY in ~25 s; 212 Keycloak users with password + TOTP; `infra/keycloak/dev-credentials.md`), `services/bff` (OIDC code + PKCE, Redis sessions, CSRF, token-bucket rate limits, 80-route allow-list proxy with SSE relay, security headers, open-redirect guard, login events + Keycloak event poller), Docker image + compose services (`payments-core-migrate`, `payments-core`, `payments-worker`, `bff`, `bff-events`), ADR 0005.

**Verification:**
- `make lint typecheck test`: ruff ✔, import-linter 2/2 kept ✔, Spectral ✔, mypy --strict ✔ (88 files), pytest **138 passed** (testcontainers Postgres 16 + pgvector).
- UC04-AC3: 100 concurrent random debits against one account — no negative balance, money conserved; Hypothesis property over arbitrary debit sequences. Opposing transfers (A→B / B→A ×60) complete without deadlock.
- UC04-AC4: zero breaks after activity; deliberately corrupted journal and balance drift are both detected. **Full seeded ledger: 221,082 journals, 0 breaks.**
- Authz matrix: 5 roles × 80 routes + anonymous (401) + CSRF on every mutation; IDOR: other customer's account → 404 on history and CSV.
- `make test-live` (stack running + seeded): password + TOTP login via Keycloak forms → BFF session → `/api/accounts` through payments_core with the real JWT ✔; wrong OTP rejected ✔; compliance officer verifies the audit chain ✔. `identity.logins` stream receives LoginSucceeded/DeviceSeen/LoginFailed.
- Bugs found and fixed during verification: Keycloak JWKS includes an encryption key (now filtered to signing keys); seed final balances computed in non-chronological order (now Σ entries); reset dropped system ledger accounts (now preserved).

**Notes:** This machine has a native PostgreSQL on 5432, so the local `.env` sets `POSTGRES_HOST_PORT=5433` (compose default stays 5432).

### Phase 2 — Payees & transfers (plan)

- **Migration 0002:** `payees`, `transfers`, `transfer_events`, `auth_challenges`, `limit_policies` (seeded), `network.external_accounts`, `network.network_payments`.
- **Domain:** name normalisation + `rapidfuzz.token_sort_ratio` bands; payee lifecycle `PENDING → COOLING → ACTIVE → DELETED`; transfer state machine as an explicit transition table (illegal transitions raise and log a security event); fees (₹2.50/₹5 + 18% GST HALF_EVEN); limits; scam questionnaire; OTP (6 digits, HMAC-SHA256 + pepper, binding hash, 5-min expiry, 3 attempts, resend after 30 s max 3).
- **Application:** `PayeesService` (name check with 20/h per-customer limit in the service, add → OTP → COOLING, delete, activation job), `TransfersService` (create with idempotency, questionnaire, OTP resend, confirm with row lock + re-score after 120 s, cancel, HELD placement, external saga: hold → outbox command → network → HMAC callback → capture or release → REVERSED; 30 s timeout job), `IdempotencyService` (Redis `SET NX` + Postgres record, request-hash mismatch → 409), notifications (in-app + Mailpit email), SSE via Redis pub/sub, dev OTP inbox (ENV=dev only).
- **Risk client interface** + deterministic `FakeRiskClient` (HTTP client + fail-safe arrive in Phase 3).
- **mock_network module:** own schema, HTTP router `/mock-network/v1/*`, behaviour config (delay 2–15 s, reject 2%, timeout 1%, forced outcomes), settlement worker posting HMAC-signed callbacks; payments_core calls it over HTTP through `NetworkClient`.
- **Seed:** historical payees, external accounts and completed transfers.
- **Tests:** UC05-AC1..6, UC04-AC1, AC2, AC5, AC6, AC8, AC9; state-machine exhaustive table test; IDOR for payees/transfers; authz.

### Phase 2 — results (2026-11-03)

**Built:** migration 0002 (payees, transfers, transfer_events, auth_challenges, limit_policies, network schema); payee domain (normalised `token_sort_ratio` name check, masking, lifecycle); transfer state machine (explicit table; illegal transitions raise + `security_events_total`), fees, limits, questionnaire; OTP (HMAC + pepper, binding hash, 5 min, 3 attempts, resend rules); `PayeesService`, `TransfersService` (idempotent create/confirm, re-score after 120 s, HOLD → HELD with reserved funds, release/reject for fraud ops, external saga with hold → command → network → HMAC callback → capture/release, 30 s timeout job), `IdempotencyService` (Redis SET NX + Postgres record, business errors replayed, canonical JSON), notifications (in-app + Mailpit after commit), dev OTP inbox (dev/test only), SSE status via Redis pub/sub, `mock_network` module (own schema, HTTP API, behaviour config, settlement worker with signed callbacks), risk client interface + deterministic fake, after-commit hooks on the unit of work; seed now loads 5,340 payees, 31,285 historical transfers, external bank directory and settlements.

**Verification:** `make lint typecheck test` green — **608 passed** (incl. 432-case exhaustive transition table). Live (`make test-live`): external transfer via BFF → payments_core → HTTP mock network → worker → signed callback → COMPLETED in ~5 s; MFA suite green.

**Bugs found in verification:** JSONB key re-ordering made idempotent replays differ (now canonical JSON); repository methods named `list` shadowed the builtin in annotations; seed `--reset` wiped `limit_policies` (now preserved and self-healing); Keycloak TOTP replay protection in quick live re-runs (helper waits for the next code).

### Phase 3 — Risk engine core (plan)

- **`pbip_features`:** `CustomerState` + `TransferContext` → `compute_features()` (pure, shared online/offline); `FeatureStore` protocol with `InMemoryStore` (offline/training, fixtures) and `RedisStore` (online, pipelined reads ≤ 20 ms) applying identical update semantics (transfers, ledger balances, payees, logins, devices, cities, failed logins, password changes, payee reputation).
- **`services/risk_engine`:** migration (`risk.assessments`, `rules`, `rulesets`, `backtests`, `model_deployments`, `drift_reports`, outbox, processed_events; seed rules R001–R011 as ruleset v1); rules DSL (safe JSON, ops `> >= < <= == != in not_in between`, `all/any/not`, validated against the registry); scoring (rule score, hard floors, `score = max(floor, rule_score)` until a model exists — ADR 0004 #9); reasons (fired rules + signals, real values, top 3); `POST /v1/score`, `GET /v1/assessments/{id}`, `/explain`; `RiskAssessed` via outbox; stream consumers updating features; async scoring of payee adds and logins; `pbip-risk-seed` (replays generated history into the online store).
- **payments_core:** `HttpRiskClient` (150 ms timeout, circuit breaker 5 failures/30 s, half-open 15 s) applying the SPEC 13.5 fail-safe with `ENGINE_UNAVAILABLE` and `risk_failsafe_decisions_total`.
- **Tests:** UC09-AC1 (8 fixtures, rules band + trigger reason), AC2 (live latency p99 at 50 req/s), AC3 (timeout, open circuit), AC4 (persistence + explain), AC8 (online/offline parity on replayed sample); DSL unit/property tests.

### Phase 3 — results (2026-11-03)

**Built:** `pbip_features` (pure `compute_features` over `CustomerState`, `InMemoryStore` + pipelined `RedisStore` with identical update semantics, fixture replay); `services/risk_engine` (migration with seed ruleset v1 R001–R011, safe JSON rules DSL validated against the registry, scoring with hard floors and rules-only blend until a model exists, plain-language reasons with real values + signals, `POST /v1/score`, assessments + `/explain`, `RiskAssessed` via outbox, stream consumers keeping online features current, async scoring of payee adds/logins and of fail-safe ALLOWs, `pbip-risk-seed`); `ml/fraud/features.py` offline training rows (chronological, leakage-free); payments_core `HttpRiskClient` (150 ms timeout, circuit breaker, SPEC 13.5 fail-safe, `risk_failsafe_decisions_total`) now the default; compose `risk-engine(-migrate)`, `risk-worker`; ADR 0006.

**Verification:** `make lint typecheck test` → **647 passed**, import-linter 4/4 kept, mypy strict 139 files. Live suite 6/6 (MFA, external transfer, risk latency, fail-safe with the engine container stopped). All 8 fixtures hit their expected rules band with a trigger-naming reason, both in-memory and through the real Redis-backed API. Latency investigation (ADR 0006): p99 went from >4 s (host-measured, cold) to 82–89 ms (in-network, warmed, single-flight cache).

### Phase 4 — Fraud ML & governance (plan)

- **Training (`ml/fraud`)**: offline rows via `features.py` (leak-free replay) → time split (months 1–4 train, 5 validation, 6 test) → LightGBM (`scale_pos_weight`, early stopping on validation PR-AUC) → isotonic calibration on validation → metrics (PR-AUC, ROC-AUC, recall@FPR 1%/2%, value-weighted recall, precision at operating threshold, single-row p99 latency) → baselines (rules-only, logistic regression, Isolation Forest) → fairness (FPR by persona, max/min ≤ 1.5 or flagged) → cost-matrix operating threshold (missed fraud = 50× false alert) → MLflow run + registry `fraud-lgbm` **only if UC09-AC5 gates pass** → generated `model_card.md`. Reason codes from LightGBM native TreeSHAP (`pred_contrib`).
- **risk_engine**: migration 0002 (`approval_requests`); model loading from MLflow (champion + challenger), SHAP reasons mapped to plain language, shadow scoring (stored, never decides); model endpoints (list + champion/challenger report, deploy challenger, promote → approval, reload); rule governance (draft → backtest over last 30 days of stored feature snapshots → submit → supervisor approval with maker ≠ checker → new ruleset version; rollback via approval); approvals inbox; drift job (PSI top-10 features + score vs training baseline, alert rate by band) + `GET /v1/drift/latest`; `pbip-risk-backfill` (historical assessments + labels for backtests/drift/dashboards).
- **Tests**: UC09-AC5 (gate logic + full-data training run), AC6 (backtest required, approval, maker ≠ checker, version increments, rollback restores), AC7 (shadow never changes decisions), AC1 full engine on the 8 fixtures.

### Phase 5 — Alerts & cases (plan)

- **Migration 0003 (`fraud_ops`)**: alerts, cases, case_events, case_actions, fraud_labels, payee_reputation, staff_ref, approval_requests (high-value closures, reimbursements, unfreeze).
- **Alert creation**: payments worker consumes `payments.transfers` (→ HELD / BLOCKED) and `risk.assessments` (async PAYEE_ADD / LOGIN with score ≥ 600). Priority BLOCK → CRITICAL, HOLD ≥ 750 → HIGH, else MEDIUM; SLA due times; same customer within 24 h links to the open case; customer notified in-app + email ("Was this you?").
- **Customer**: alerts list, respond CONFIRMED (auto-release held payment only if score < 750) / NOT_ME (freeze outgoing immediately, alert → CRITICAL), self-freeze, security events.
- **Staff**: queue scoped to the analyst's queues (supervisors see all), assign/reassign, case view (masked PII, transfer + timeline, payee + reputation, assessments), notes, actions (release, reject, block payee → reputation, freeze, unfreeze [supervisor], reimburse via `FRAUD_WRITE_OFF` journal [maker-checker]), close with outcome (> ₹1,00,000 at risk needs a different supervisor), reveal PII with reason (audited).
- **SLA job** with controllable clock: breach → escalate to supervisor queue + `SlaBreached` + metric.
- **Labels**: outcomes → `fraud_ops.fraud_labels` + `CaseClosed` → risk_engine `risk.fraud_labels` + payee reputation; training merges analyst labels (`--db-labels`).
- **Tests**: UC10-AC1..6, IDOR/authz for alerts and cases.

### Phase 4 — results (2026-11-03)

**Built:** `ml/fraud` (leak-free offline rows, time split, LightGBM + isotonic calibration, cost-matrix operating threshold, baselines, fairness by persona, metric gates, MLflow run + registry `fraud-lgbm`, generated `model_card.md`, `--db-labels` analyst-label merge, backfill of historical assessments + labels + champion bootstrap); risk_engine model artefact (shared encoding, TreeSHAP reasons via LightGBM `pred_contrib`, no sklearn on the scoring path, single-threaded predict), champion + shadow challenger with hot reload from MLflow (every process polls), governance (draft → 30-day backtest → submit → maker-checker approval → new ruleset version; retire; rollback via approval; approvals inbox; challenger deployment; promotion requiring ≥ 1,000 shadow scores + approval; champion-vs-challenger report), nightly drift (PSI top-10 features + score, alert rate by band). ADR 0007 (model may raise, never lower the rules' requirement; fixture full-engine bands), ADR 0008 (rule R012, ruleset v2). Generator made realistic (genuine device changes, password resets, large legitimate payments) after the first model scored a suspicious recall 1.0 / PR-AUC 0.999.

**Model (fraud-lgbm-v2, synthetic data):** test month recall@FPR2% 1.00, PR-AUC 0.980, beats rules-only (0.76 recall) and Isolation Forest; **fairness flagged** (student FPR much lower than other personas, ratio > 1.5) — recorded in the model card. Live: champion downloaded from MLflow and scoring with SHAP reasons; in-network p99 86–125 ms at 50 req/s with the model loaded.

### Phase 5 — results (2026-11-03)

**Built:** migration 0003 (`fraud_ops`), alert raising from HELD/BLOCKED transfers and high async scores (idempotent per source event, case linking within 24 h), customer alerts + "Was this you?" (NOT_ME freezes immediately; CONFIRMED auto-releases only below 750), self-freeze, security events, analyst queue scoped by queue/assignment (supervisors see all), assign/reassign, case view with masked PII, notes, actions (release, reject, block payee → reputation, freeze, supervisor-only unfreeze, maker-checker reimbursement journal from `FRAUD_WRITE_OFF`), close with outcome (> ₹1,00,000 needs a different supervisor), approvals, audited PII reveal, SLA escalation job, fraud overview KPIs, labels → `fraud_ops.fraud_labels` and `CaseClosed` → risk labels + payee reputation.

**Verification (Phases 4–5):** `make lint typecheck test` → **672 passed**, import-linter 4/4, mypy strict 160 files; live suite 6/6.
