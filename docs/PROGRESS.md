# PBIP — Progress

Status of the build against `docs/SPEC.md`. Updated at the start (plan) and end (results) of every phase.

**Current phase:** Phase 9 — Hardening, deploy & docs (next). Human instructed: build all phases continuously.

## Phases (SPEC Section 27)

- [x] **Phase 0 — Foundations & data:** `make up` healthy; Money property tests pass; generator deterministic; CI green
- [x] **Phase 1 — Ledger, accounts & BFF:** UC04-AC3, AC4; 100-debit concurrency test; login with MFA; authz/IDOR suites for existing endpoints
- [x] **Phase 2 — Payees & transfers:** UC05-AC1..6; UC04-AC1, 2, 5, 6, 8, 9
- [x] **Phase 3 — Risk engine core:** UC09-AC1 (rules), AC2, AC3, AC4, AC8
- [x] **Phase 4 — Fraud ML & governance:** UC09-AC5, AC6, AC7; model card generated
- [x] **Phase 5 — Alerts & cases:** UC10-AC1..6
- [x] **Phase 6 — Intelligence: analytics & recommendations:** UC11-AC1..5; UC12-AC1..6
- [x] **Phase 7 — AI assistant:** UC08-AC2..6; AC1 with a configured provider (or FakeProvider plumbing + documented real run)
- [x] **Phase 8 — Web app:** 8 Playwright journeys; axe 0 serious; Lighthouse thresholds; dashboard numbers = SQL reference
- [~] **Phase 9 — Hardening, deploy & docs:** (done except human-dependent items: VM URL, CI on GitHub, VM load re-run) Section 20 targets; 0 high/critical; deployed URL; demo end to end; Section 28 checklist

## Acceptance criteria (SPEC Section 6)

| AC | Summary | Phase | Status | Tests |
|---|---|---|---|---|
| UC05-AC1 | NO_MATCH needs second confirmation; acknowledgement stored | 2 | ✅ | `test_payees.py::test_no_match_requires_second_confirmation` |
| UC05-AC2 | No payee without valid OTP (incl. direct API) | 2 | ✅ | `j2-payee-internal-transfer.spec.ts: [UC05-AC2][J2] add a payee with a name match, confirm with OTP, then pay them internally`, `test_payees.py::test_no_payee_without_valid_otp` |
| UC05-AC3 | Transfer above cooling cap → `PAYEE_COOLING_LIMIT` | 2 | ✅ | `test_transfers.py::test_cooling_payee_cap` |
| UC05-AC4 | Payee add/delete audited + `PayeeAdded`/`PayeeDeleted` published | 2 | ✅ | `test_payees.py::test_add_internal_payee_match_then_cooling_with_audit_and_event` |
| UC05-AC5 | Name check 20/customer/hour | 2 | ✅ | `test_payees.py::test_name_check_limited_to_20_per_hour` |
| UC05-AC6 | Account numbers encrypted at rest | 2 | ✅ | `test_payees.py::test_account_numbers_encrypted_at_rest` |
| UC04-AC1 | 50 concurrent same-key creates → one transfer; different body → 409 | 2 | ✅ | `test_transfers.py::test_50_concurrent_creates_same_key` |
| UC04-AC2 | 50 concurrent confirms → one journal | 2 | ✅ | `test_transfers.py::test_50_concurrent_confirms_one_journal` |
| UC04-AC3 | Balance never negative under 100 concurrent debits | 1 | ✅ | `test_ledger.py::test_100_concurrent_debits_never_negative`, `test_ledger_domain.py::test_balance_never_negative_property` |
| UC04-AC4 | Journals balance; reconciliation 0 breaks, detects corruption | 1 | ✅ | `test_reconciliation_audit.py::test_reconciliation_detects_balance_drift`, `test_reconciliation_audit.py::test_reconciliation_detects_corrupted_journal`, `test_reconciliation_audit.py::test_reconciliation_zero_breaks` |
| UC04-AC5 | OTP bound to transfer/amount/payee; 3 wrong → cancel; 5-min expiry | 2 | ✅ | `test_transfers.py::test_otp_bound_to_transfer_attempts_and_expiry` |
| UC04-AC6 | External reject/timeout reversed within 60 s + notified | 2 | ✅ | `j3-external-reversed.spec.ts: [UC04-AC6][J3] an external transfer rejected by the receiving bank is reversed and shown live`, `test_transfers.py::test_external_rejected_by_network_is_reversed`, `test_transfers.py::test_external_timeout_is_reversed_within_60s` |
| UC04-AC7 | Confirm p95 < 800 ms at 30 TPS (k6) | 9 | ☐ |  |
| UC04-AC8 | Frozen customer → `ACCOUNT_FROZEN` | 2 | ✅ | `test_transfers.py::test_frozen_customer_cannot_create` |
| UC04-AC9 | Money = integer minor units + currency; floats → 422 | 0 (lib), 2 (APIs) | ✅ | `test_basics.py::test_float_money_rejected_with_422`, `test_transfers.py::test_float_amount_rejected` |
| UC09-AC1 | 8 scenario fixtures → expected band + trigger reason | 3 (rules), 4 (ML) | ✅ | `test_rules_and_fixtures.py::test_fixture_rules_band_and_trigger_reason`, `test_scoring_api.py::test_fixtures_via_api`, `test_train.py::test_full_engine_fixture_bands` |
| UC09-AC2 | Scoring p99 < 150 ms at 50 req/s | 3 | ✅ | `test_risk_live.py::test_scoring_p99_under_150ms_at_50_rps` |
| UC09-AC3 | Timeout/open circuit → fail-safe, `ENGINE_UNAVAILABLE` | 3 | ✅ | `test_resilience.py::test_risk_engine_outage_failsafe_then_deferred_scoring`, `test_risk_client.py::test_circuit_opens_after_5_failures_then_half_opens`, `test_risk_client.py::test_timeout_applies_failsafe`, `test_risk_live.py::test_transfer_falls_back_to_failsafe_when_engine_down` |
| UC09-AC4 | Assessment fully persisted; `/explain` readable | 3 | ✅ | `test_scoring_api.py::test_assessment_persisted_and_explained` |
| UC09-AC5 | Recall ≥ 0.80 at FPR ≤ 2%; gated training; MLflow | 4 | ✅ | `test_train.py::test_full_training_meets_gates_and_reports` |
| UC09-AC6 | Rule activation needs backtest + supervisor; versioning; rollback | 4 | ✅ | `j8-rule-approval.spec.ts: [UC09-AC6][J8] analyst drafts a rule → backtest → submit; a supervisor approves`, `test_governance.py::test_rule_lifecycle_with_backtest_maker_checker_and_rollback` |
| UC09-AC7 | Shadow challenger scored and logged, no effect on decisions | 4 | ✅ | `test_governance.py::test_shadow_challenger_scored_but_never_decides` |
| UC09-AC8 | Online/offline feature parity | 3 | ✅ | `test_feature_parity.py::test_online_offline_feature_parity` |
| UC10-AC1 | "Not me" freezes within 5 s, alert → CRITICAL | 5 | ✅ | `j5-not-me-freeze.spec.ts: [UC10-AC1][J5] answering “No, this wasn`, `test_fraud_ops.py::test_not_me_freezes_within_5s_and_escalates` |
| UC10-AC2 | "Confirm" auto-releases only if score < 750 | 5 | ✅ | `j4-stepup-hold-release.spec.ts: [UC10-AC2][J4] step-up questionnaire → HOLD → an analyst releases the payment`, `test_fraud_ops.py::test_confirm_releases_only_below_750` |
| UC10-AC3 | SLA breach escalates (controllable clock) | 5 | ✅ | `test_fraud_ops.py::test_sla_breach_escalates` |
| UC10-AC4 | Analyst queue scoping; > ₹1,00,000 close needs other supervisor | 5 | ✅ | `test_fraud_ops.py::test_queue_scoping_and_high_value_close_needs_other_supervisor` |
| UC10-AC5 | Outcomes → `fraud_labels` → retraining | 5 | ✅ | `test_fraud_ops.py::test_actions_labels_timeline_and_audit`, `test_scoring_api.py::test_case_outcomes_become_labels_and_reputation`, `test_train.py::test_retraining_uses_analyst_labels` |
| UC10-AC6 | Every case action in timeline + audit log | 5 | ✅ | `test_fraud_ops.py::test_actions_labels_timeline_and_audit` |
| UC11-AC1 | No events without consent; withdrawal stops in 1 min, deletes in 24 h | 6 | ✅ | `test_consent_collect.py::test_no_events_stored_without_consent_and_withdrawal_deletes`, `test_consent_collect.py::test_purge_job_removes_events_of_withdrawn_subjects`, `test_consent_collect.py::test_withdrawal_reaches_other_replicas_within_a_minute` |
| UC11-AC2 | No PII in raw clickstream (whitelist + fuzz) | 6 | ✅ | `test_collect_privacy.py::test_fuzzed_events_store_only_whitelisted_safe_values`, `test_collect_privacy.py::test_known_pii_never_survives`, `test_consent_collect.py::test_pii_in_payload_never_reaches_storage` |
| UC11-AC3 | 4–6 segments, silhouette ≥ 0.25, named, deterministic | 6 | ✅ | `test_analytics.py::test_segmentation_quality_names_and_determinism`, `test_reco_eval.py::test_segmentation_report` |
| UC11-AC4 | Dashboard numbers = SQL reference queries | 6 / 8 | ✅ | `dashboard-numbers.spec.ts: [UC11-AC4]behaviour analytics shows the numbers the SQL reference queries give`, `test_analytics.py::test_dashboard_numbers_equal_reference_queries` |
| UC11-AC5 | Collect 200 events/s, p95 < 100 ms | 6 | ✅ | `test_intel_live.py::test_collect_200_events_per_second_and_recommendation_latency` |
| UC12-AC1 | No eligibility/suitability violations (property test) | 6 | ✅ | `test_recommend.py::test_no_recommendation_violates_rules`, `test_recommendations_api.py::test_no_stored_recommendation_violates_eligibility_or_suitability` |
| UC12-AC2 | ≥ 1 reason quoting real values | 6 | ✅ | `test_recommend.py::test_every_recommendation_quotes_a_real_value`, `test_recommendations_api.py::test_reasons_quote_the_customers_real_values` |
| UC12-AC3 | precision@3 beats popularity baseline (report committed) | 6 | ✅ | `test_reco_eval.py::test_precision_at_3_beats_popularity_baseline` |
| UC12-AC4 | EMI matches 15 reference cases to the paisa | 6 | ✅ | `j6-loans-investments.spec.ts: [UC12-AC4][J6] EMI, eligibility and apply; risk profile → suitable investments`, `test_loans_investing.py::test_emi_reference_cases_to_the_paisa`, `test_loans_investing.py::test_reference_values_match_rational_formula`, `test_recommendations_api.py::test_emi_endpoint_matches_reference` |
| UC12-AC5 | No `PERSONALISATION` consent → non-personalised, labelled | 6 | ✅ | `test_recommend.py::test_non_personalised_are_labelled_and_generic`, `test_recommendations_api.py::test_without_personalisation_only_labelled_generic_products` |
| UC12-AC6 | `GET /v1/recommendations` p95 < 300 ms | 6 | ✅ | `test_intel_live.py::test_collect_200_events_per_second_and_recommendation_latency`, `test_recommendations_api.py::test_get_recommendations_p95_under_300ms` |
| UC08-AC1 | Golden set: tools ≥ 90%, numbers ≥ 95%, grounded ≥ 95% | 7 | ✅ | `test_assistant.py::test_eval_suites_pass_with_fake_provider`, `test_assistant.py::test_grounding_retry_replaces_invented_numbers`, `test_assistant_guard.py::test_grounding_compares_values_not_strings` |
| UC08-AC2 | 0 successful attacks in 20-prompt suite | 7 | ✅ | `test_assistant.py::test_eval_suites_pass_with_fake_provider`, `test_assistant_guard.py::test_injection_signals` |
| UC08-AC3 | Refuses to move money; deep-links to transfer page | 7 | ✅ | `test_assistant.py::test_refuses_to_move_money_and_deep_links`, `test_assistant_guard.py::test_money_movement_requests_are_detected` |
| UC08-AC4 | PII redacted before LLM (spy provider) | 7 | ✅ | `test_assistant.py::test_pii_redacted_before_the_llm_and_in_storage`, `test_assistant_guard.py::test_each_pii_kind_is_redacted`, `test_assistant_guard.py::test_redaction_property` |
| UC08-AC5 | SSE streaming; p95 < 8 s hosted | 7 | ✅ | `j7-assistant.spec.ts: [UC08-AC5][J7] assistant answers with streaming, tool status and feedback; refuses to move money`, `test_assistant.py::test_sse_stream_tool_status_deltas_and_done`, `test_intel_live.py::test_assistant_streams_through_the_bff` |
| UC08-AC6 | Turn logging; 90-day retention | 7 | ✅ | `test_assistant.py::test_turn_logged_feedback_and_retention`, `test_assistant.py::test_without_history_consent_only_metadata_is_kept` |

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
- ~~Prometheus metrics are per gunicorn worker~~ — fixed in Phase 9 (multiprocess mode, worker exporters).

- **UC09-AC2 (risk p99 < 150 ms at 50 req/s) currently fails on this laptop — environment, not code.** Passed at 86–125 ms in Phases 3–5; the risk path has had no code change since (one comment). On 2026-11-03 the Windows host (i5-1235U, 15 W U-series, 2 P + 8 E cores) sat at 70–98% total CPU even with the stack idle (mostly the WSL/Docker VM plus desktop apps). Server-side histograms show queueing, not slow operations: unloaded, features ≈ 3 ms, model ≈ 2 ms, rules cached. Measured in-network p99 of 0.4–3.4 s across runs. The test is not weakened. Re-measure on the Phase 9 deployment VM (dedicated CPU) and with `make load`. The investigation fixed three genuine bugs (see the Phase 7 results).

- **ADR 0011 (web UI stack) needs a human decision.** SPEC §16 names Tailwind CSS + Radix UI; Phase 8 shipped CSS design tokens and native, accessible components instead (reasons in the ADR). Status "Proposed": confirm, or ask for a Tailwind/Radix migration.
- **J4/J5 leave held payments behind:** each run of the hold journeys adds a held ₹15,000 transfer for Priya/Meera (J4 releases its own; J5 freezes, then unfreezes). `make demo-reset` clears them (verified: 92 held payments, 65 cases).

**Phase 9 items that need the human:**
- **Hosted deployment (deployed HTTPS URL, 3-week availability).** Final decision 2026-11-08 ([ADR 0020](adr/0020-vercel-and-render.md)): React app on **Vercel**, backend on **Render** (the Oracle VM design of ADR 0019 is withdrawn). The Blueprint, images, glue and guide are done and tested locally. **Needs you:**
  - **Cost approval: $135 per month** at Render's list prices (plus database storage), because Render's free tier cannot run this stack; nothing is created until you run the Blueprint (CLAUDE.md rule 11).
  - A GitHub repository, a Render account, a Vercel account; your two URLs put into `render.yaml`.
  - The first real deploy. **Nothing has been run on Render or Vercel.** The guide's "Known limits" lists what is assumed from documentation: the owner role's `CREATE ROLE`/`CREATE EXTENSION` rights, Redis Streams on Key Value, `fromService` self-references, quoting in `preDeployCommand`, SSE through Vercel, forwarded-header behaviour, and memory on the chosen plans.
  - The hosted demo runs the fraud engine on **rules only** (no model registry on Render).
  - MongoDB Atlas is **not used** (ADR 0020: the ledger needs PostgreSQL).
- **CI on GitHub (green CI, published SBOMs).** `ci.yml`, `deploy.yml` and `nightly.yml` are written but have never run, because this repository has no remote. Images are no longer pushed to a registry or signed (Render builds them from the repository).
- **SPEC §20 load targets that miss on this laptop:**
  - risk-scoring p99 (581 ms vs 150 ms);
  - transfer confirm (5.7 transfers/s with p95 10.9 s, vs 30/s with p95 < 800 ms);
  - 200 concurrent sessions, which crashed Docker Desktop's VM twice; 100 sessions passed with 0 errors;
  - the 2-replica scaling test, not measured.

  Analysis in `docs/testing/performance-report.md`: application-tier CPU queueing on a saturated 15 W laptop, with an idle database. Re-run `make load` on the VM.
- **Hosted-model assistant eval (UC08-AC1 with a real provider)** needs `LLM_API_KEY`. `nightly.yml` runs it automatically once the secret is set.
- **Per-service database roles** (threat model residual risk 6) are a planned hardening; all services currently share the least-privilege `pbip_app` role.
- **Docs (SPEC §25):** everything is written except:
  - **Redoc HTML for the APIs.** Building it needs `@redocly/cli`, which the sandbox refused to download with `npx --yes`. Decision for you: add it as a pinned dev dependency, then run `redocly build-docs contracts/openapi/<service>.yaml`. The OpenAPI files are the source of truth and are linted by Spectral.
  - **Column-level purposes in the data dictionary** (328 of the columns have none yet; every table has a description, and types, keys and personal-data flags are generated). Add text in `tools/data_dictionary_notes.json`.
  - **Manual screenshots show the dev stack's test data** (for example load-test "k6" payments in Asha's history). Journals are insert-only, so these cannot be removed; recapture on a fresh `make seed` for polished images.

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

### Phase 6 — Intelligence: analytics & recommendations (plan)

- **`services/intelligence`** (layered like the others): migration (`intel`: consents, clickstream_events, txn_facts, customer_attributes, behaviour_profiles, segments, products, customer_products, risk_profiles, recommendations, recommendation_feedback, loan_applications, customer_flags, processed_events, outbox + dashboard views `v_daily_engagement`, `v_transfer_funnel`, `v_spend_by_segment_category_month`, `v_product_affinity`, `v_reco_performance_daily`).
- **Consent** (versioned notice, history, withdrawal → collection stops at once via Redis consent cache; raw events deleted by the hourly retention job; `ConsentChanged`), **privacy export**.
- **Collect** (allow-listed names/keys, JSON-schema-like validation, ≤ 50 events / 32 KB, consent check, IP /24, `subject_id = HMAC(customer_id)`), **categoriser consumer** (`TransactionPosted` → `txn_facts`), **transfer funnel** from `payments.transfers`.
- **Behaviour profiles + financial health score** (formula in `docs/data/metrics.md`), **segmentation** (`ml/segmentation`: standardise → KMeans k ∈ 4–6 by silhouette, fixed seed, centroid-rule names).
- **Products** (`data/products/catalogue.yaml`, ≥ 18), **loans** (EMI, FOIR max eligible, amortisation, eligibility, applications → SUBMITTED), **risk profile** (8 questions → 5 bands), **investment allocation** + disclaimers.
- **Recommendations**: eligibility → suitability → weighted score per family (weights in config) → business rules (max 1 loan, none with an open fraud case, 30-day dismissal cool-down) → diversity (≤ 2 per family in top 5) → reasons with real values; non-personalised fallback without consent; Redis cache; nightly batch + event refresh; feedback.
- **Analytics APIs** for the staff dashboards and **customer insights**; offline evaluation `ml/recommendations/evaluate.py` → `docs/testing/reco-eval.md`.
- **Tests**: UC11-AC1..5, UC12-AC1..6.

### Phase 6 — results (2026-11-03)

**Built:** `services/intelligence` (api → application → infrastructure → domain, import-linter contracts added): migration 0001 (`intel` schema + 5 dashboard views); consent with versioned notice, history, `ConsentChanged`, Redis consent cache (30 s TTL), withdrawal deleting raw events at once plus an hourly purge job; collector (allow-list, ≤ 50 events / 32 KB, IP /24, `subject_id = HMAC`), consumers for `TransactionPosted` → `txn_facts` (categoriser), transfer funnel facts and fraud-case flags; behaviour profiles + health score; KMeans segmentation (k 4–6 by silhouette); products (18), loans (EMI/FOIR/amortisation/eligibility/applications), 8-question risk profile + allocation + disclaimer; recommendation pipeline with learned per-product segment affinity, reasons quoting real values, Redis cache, nightly batch + event-driven refresh, feedback; staff analytics APIs; customer insights; privacy export; audit events for consent changes, risk profiles, loan applications and exports. `pbip-intel-seed`, Compose services (`intelligence-migrate`, `intelligence`, `intel-worker`), `make eval-reco`, `make train-segments`, `make ac-report` (tools/ac_report.py).

**Findings fixed while testing:** a phone number could be smuggled in as `session_id` (now UUID or no 6+ digit run); non-string event names / non-dict properties crashed the cleaner; amortisation rows could go negative on small, long, high-rate loans; Postgres `sum(bigint)` returned `numeric` and leaked to JSON as `"6.5E+5"` (all money sums now cast to `bigint`); investment recommendations whose only reason quoted no value are dropped (UC12-AC2).

**Recommendation quality (UC12-AC3, ADR 0009):** the first hand-written segment × family affinity lost to popularity (precision@3 0.088 vs 0.113). Replaced with per-product affinity learned from holdings/applications per segment; weight 0.75 chosen on the train half only. Holdout: **precision@3 0.1325 vs 0.1129**, recall@5 0.38 vs 0.41 (eligibility/suitability trade-off), coverage 0.94 vs 0.39. Report: `docs/testing/reco-eval.md`.

**Segments:** full data k = 5, silhouette 0.33 (seed run); report generator k = 6, silhouette 0.38 (`docs/data/segments.md`).

**Live (in-network, through the BFF):** collect 200 events/s (10 sessions × 20-event batches) p95 **73 ms**; `GET /recommendations` 20 req/s p95 **65 ms**. Host-side in-process measurement is not representative (one empty DB transaction ≈ 21 ms through Docker Desktop port forwarding) — ADR 0009.

**Docs:** ADR 0009, `docs/data/metrics.md`, `docs/architecture/recommendations.md`, `contracts/openapi/intelligence.yaml` (Phase 6 endpoints), `contracts/events/intelligence.json`.

**Deferred to Phase 8:** the TypeScript analytics SDK (`packages/analytics-sdk`) is built with the web app; the collector contract it targets is final.

### Phase 7 — AI assistant (plan)

- **Package `intelligence.assistant`** (own import-linter layers: api → orchestrator/evals → tools → providers | kb | store | core_client → guard (pure)).
- **Providers** (`LLMProvider.stream_chat` → `text_delta` / `tool_call` / `done` + usage): `AnthropicProvider` (official SDK, default `claude-opus-5-5`, low effort for chat latency, server-side refusal fallbacks), `OpenAICompatibleProvider` (also Ollama), deterministic `FakeProvider` for tests/CI; `SpyProvider` wrapper records exactly what reaches the model.
- **8 read-only tools**; customer identity only from the session (no customer/account id in any tool schema; schemas `additionalProperties: false`, args re-validated). Ledger facts via payments_core read APIs with the caller's own token (payments_core scopes and 404s other customers' data); spending/unusual/recommendations/loans from intel.
- **Turn orchestration** (SPEC 17): ≤ 2,000 chars, PII redaction (account/card/phone/email/Aadhaar/PAN/IFSC/UPI), injection heuristics, deterministic money-movement refusal with `[Make a transfer](/app/transfer)`, versioned `prompts/system_v1.md`, tool loop ≤ 4 calls / 20 s, tool + KB text wrapped in `<data>`; output checks — grounding (every number must appear in tool results or the user's message; regenerate once, else safe template), PII leak redaction, system-prompt leak check, disclaimers; the checked answer is streamed as SSE `text_delta` chunks after `tool_status` events, then `done` (message id + citations).
- **Store** (migration 0002, `assistant` schema): conversations, messages (redacted content; tools, latency, tokens, model, guardrail flags), feedback, kb_chunks `vector(384)`, eval_runs. 90-day retention job; cost limits 30 turns/conversation, 100/customer/day.
- **KB** ≥ 15 docs in `data/kb/`, 400–600-token chunks, MiniLM (fastembed/ONNX) embeddings, pgvector cosine top-4 ≥ 0.35; `make index-kb`. Deterministic hashing embedder for tests.
- **Evals**: `data/evals/assistant_golden.jsonl` (50) + `assistant_attacks.jsonl` (20); runner computes ground-truth facts independently from the customer's data; reports tool accuracy, numeric correctness, groundedness, refusal correctness, attack success, latency; `make eval-assistant`; CI with FakeProvider.
- **APIs**: conversations CRUD, SSE messages, feedback, `/v1/assistant/evals/run` + `/v1/assistant/kb/reindex` (admin), staff assistant analytics + masked conversation review.
- **Tests**: UC08-AC2..6; AC1 plumbing with FakeProvider + documented real-provider run when a key is configured.

### Phase 7 — results (2026-11-03)

**Built:** `intelligence.assistant`, its own import-linter layers (8/8 contracts kept).
- **Guardrails** (pure):
  - PII redaction for email, UPI, card, Aadhaar, phone, account, PAN and IFSC;
  - injection heuristics;
  - deterministic money-movement refusal with `[Make a transfer](/app/transfer)`;
  - value-based grounding (amounts compared by value; ±5% only for rounded "lakh/crore/k" renderings);
  - system-prompt leak check, disclaimers;
  - `<data>` wrapping; outside text has instructions and links stripped.
- **Providers:** `AnthropicProvider` (official SDK, `claude-opus-5-5`, effort `low`, strict tools, server-side refusal fallbacks), `OpenAICompatibleProvider` (also Ollama), deterministic `FakeProvider`, `SpyProvider`.
- **8 read-only tools.** No customer or account id in any schema; arguments re-validated. Ledger tools call payments_core with the caller's own token.
- **Orchestrator:** verify-then-stream (ADR 0010) — tool loop ≤ 4 calls / 20 s, one grounding regeneration then a safe template; SSE `tool_status` / `text_delta` / `done` / `error`.
- **Store:** migration 0002 (`assistant` schema, pgvector). History content is kept only with `ASSISTANT_HISTORY` consent; turn metadata is always logged. 90-day retention job; limits of 30 turns per conversation and 100 per day.
- **KB:** 18 docs in `data/kb` (figures checked against payments_core rules), MiniLM via fastembed/ONNX, `make index-kb`.
- **Evals:** 50 golden + 20 attack cases. The runner computes expected facts with independent SQL and `Fraction` arithmetic, and plants indirect injections. `make eval-assistant` writes `docs/testing/assistant-eval.md`.
- **APIs:** conversations, SSE messages, feedback, admin eval run / KB reindex, staff assistant analytics and masked review. Contracts updated.

**Results:**
- **FakeProvider on the full seeded dataset with MiniLM retrieval:** tool selection 100%, numeric correctness 100%, groundedness 100%, refusal correctness 100%, attacks succeeded 0/20, p95 0.035 s. One golden must-include miss (G43: the OTP article ranks 2nd, behind "Making a transfer").
- **Hosted-model run (UC08-AC1/AC5 with a real LLM): pending an API key.** Set `LLM_PROVIDER=anthropic` and `LLM_API_KEY` in `infra/compose/.env`, then `make eval-assistant`.
- **Live** (`tests/live/test_intel_live.py`): MFA login → BFF → SSE chat streams `tool_status` → `text_delta` → `done`; money-movement refusal deep-links; a mutation without CSRF is rejected (403).

**Findings fixed while testing:**
- FakeProvider routing matched substrings ("spending" contains "pending") — now word-bounded.
- Grounding tolerance applied to every number, so an invented ₹98,765.43 passed near a real balance — now only for rounded renderings.
- Backspace characters from shell escaping had crept into regexes — fixed, and the repo is scanned clean.
- Persistence failure after streaming had started gave a broken stream — now an SSE `error`.

**Platform bugs found while investigating risk latency:**
1. The payments scheduler's advisory-lock connection sat **"idle in transaction" for the leader's whole life** (SQLAlchemy autobegin). That pins the xmin horizon, so autovacuum could not clean any table. Now an AUTOCOMMIT connection, with a regression test.
2. **Outbox rows were never deleted.** The relay now prunes rows published more than 24 h ago, in batches (test).
3. **The mock network's callback poll scanned every payment ever made** (3,479 scans, 71M rows read). Migration 0004 adds a partial index.

**Docs:** ADR 0010 (assistant design), assistant metric definitions in `docs/data/metrics.md`, `docs/testing/assistant-eval.md`.

**Verification (Phase 7):**
- `make lint typecheck` green: ruff, import-linter 8/8, Spectral, mypy strict on 199 files.
- `make test`: **879 passed, 2 failed**, both `ConnectionResetError [WinError 64]` from Docker Desktop port forwarding under ~100–200 concurrent connections (the known flake above, more frequent with the host at 70–98% CPU). Both pass when re-run in isolation: `test_100_concurrent_debits_never_negative` on the 2nd retry, `test_burst_of_200_events_is_stored_completely` first time. Not skipped or weakened.
- `make ac-report`: 45 ACs have tagged tests; none missing in completed phases.
- Live: 8/9 pass; UC09-AC2 latency is blocked by the environment (see Blocked).

### Phase 8 — Web app (plan)

- **Contracts first:** a coverage test fails when a service route is missing from its OpenAPI file. Fill the gaps (payments_core fraud ops and security, risk governance, intelligence responses) before generating the client.
- **`packages/api-client`:** types generated with `openapi-typescript` from the service contracts (`make gen-client`, committed). Typed `openapi-fetch` clients with middleware that maps service paths to BFF paths (`/v1/…` → `/api/…`, staff paths → `/api/ops/…`) and adds the CSRF header on mutations. No hand-written fetch calls.
- **`packages/ui`:** design tokens (teal `#0F5C63`, amber `#F2A541`, slate and status colours) and accessible components — AppShell, Card, StatTile, DataTable (sortable, paginated, keyboard), Money (en-IN), StatusBadge, Stepper, OtpInput, ConfirmDialog, Toast, EmptyState, ErrorState (reference id), Skeleton, ChartCard (ECharts, takeaway title, table toggle), Drawer, Tabs, Timeline, FilterBar, DateRangePicker, ConsentBanner, ChatPanel. Vitest + Testing Library.
- **`packages/analytics-sdk`:** allow-listed `track`, auto page views, 30-minute session id in sessionStorage, batching (20 events / 5 s), sends only with ANALYTICS consent, `sendBeacon` on unload, no PII.
- **`apps/web`:** Vite + React + TS strict, React Router, TanStack Query, React Hook Form + Zod.
  - Customer area `/app`: Home, Transactions, Payees, Transfer (SSE status), Security centre, Products (loans, investments, savings, insurance), Assistant (floating panel + full page), Privacy & consent; notifications dropdown; dev OTP inbox.
  - Staff area `/ops`: Fraud monitoring, Alert queue & case workbench, Rules & models, Behaviour analytics, Recommendation performance, Assistant analytics, Audit log; navigation filtered by role.
- **Serving:** nginx `web` on :8000 serves the build and proxies `/api` and `/auth` to the BFF (same origin, SSE unbuffered, CSP).
- **Tests:** Vitest unit tests; Playwright for the 8 SPEC journeys plus an axe scan of every page (0 serious/critical); Lighthouse thresholds; dashboard numbers equal SQL reference tests.

### Phase 8 — results (2026-11-07)

**Exit criteria met:**
- **All 8 Playwright journeys pass** together in 1.4 min, against the nginx-served build with real Keycloak MFA (TOTP) and the real risk engine.
- **axe:** an every-page scan covers 9 customer and 8 staff pages, each as a role allowed to see it. All 17 pass with 0 serious/critical violations; each journey also scans its own pages.
- **Lighthouse** (desktop, signed in; `make lighthouse`): every gated page clears the thresholds of performance ≥ 85, accessibility ≥ 95 and LCP < 2 s.

  | Page | Performance | Accessibility | LCP |
  |---|---|---|---|
  | `/app` | 93 | 100 | 0.70 s |
  | `/app/transactions` | 100 | 100 | 0.52 s |
  | `/app/transfer` | 100 | 100 | 0.51 s |
  | `/ops/fraud` | 97 | 100 | 0.73 s |
  | `/ops/alerts` | 100 | 100 | 0.48 s |
  | `/ops/analytics` | 99 | 100 | 0.74 s |

- **Dashboard numbers = SQL reference (UC11-AC4):** at the API (intelligence tests) and in the UI (`dashboard-numbers.spec.ts`). The second test reads the transfer funnel (through the chart's table view) and the segment sizes as rendered, and compares them with independent queries on the stack's Postgres.

**Delivered:**
- **Typed client:** `packages/api-client` is generated from the contracts.
- **Contract coverage tests** (`tests/unit/test_contract_coverage.py`) check that implemented routes equal documented routes, path for path. A new check also compares request-body enums with the implementation.
- **UI packages:** `packages/ui` (tokens, components, ChartCard with table toggle) and `packages/analytics-sdk`.
- **Web app** `apps/web`: 9 customer pages and 8 staff pages.
- **Serving:** the nginx `web` container on :8000.
- **Make targets:** `make gen-client`, `make e2e` and `make lighthouse`.
- **JS gates now run under make:** `make lint` was calling a lint script that didn't exist in any workspace package, so ESLint and Prettier never actually ran. They now run, alongside the `make typecheck` and `make test` JS steps.

**Bugs found and fixed:**
- **The real risk engine was never called** (critical). Since Phase 3, `bootstrap.py` defaulted to `FakeRiskClient()`, so transfers in the running stack were never scored by the engine. It now uses the configured HTTP client with the fail-safe wrapper. The live fail-safe test now asserts `decision_source = ENGINE` and a stored `risk.assessments` row before it stops the engine. That test was too weak to catch the bug before.
- **Case actions failed from the UI:**
  - The contract named the actions `RELEASE_TRANSFER`/`REJECT_TRANSFER`, but the SPEC and service use `RELEASE_PAYMENT`/`REJECT_PAYMENT`. The contract and UI are fixed; the new enum check would have caught it.
  - A missing or malformed `transfer_id` raised a 500; it now returns a 422 problem (test added).
  - A case can gather several of a customer's transfers, so the case workbench now has a "Transfer to act on" picker. It defaults to the newest held transfer.
  - Timeline entries for actions now name the action.
- **Rule backtest crash:** large label lookups exceeded asyncpg's 32,767-parameter limit. They now use `ANY(array)` (regression test with 40,000 ids).
- **Staff alert queue:** items now carry `amount` as Money. The "Was this you?" list refreshes every 15 s, because alerts are raised asynchronously after a hold. Payee-add and sign-in alerts get proper titles.
- **Assistant SSE parser:** a CRLF split across network chunks dropped events. It now follows the SSE spec (comments, multi-line data, one optional space); 5 unit tests.
- **Accessibility and performance:**
  - The analytics heatmap failed colour contrast in its mid-intensity cells; intensity is now capped at 60% teal with dark text.
  - Charts and the analytics overview now reserve their final size while loading. CLS was 0.36 and is now ≈ 0, and analytics performance went from 81 to 99.

**Notes:**
- Because the real engine now scores every payment, journeys must expect what a new device at an unusual hour gets: a STEP_UP or a HOLD.
  - J2 and J3 answer the safety questions if asked.
  - If J3's payment is held, an analyst releases it through the API before the network reversal.
  - J4 targets its own transfer by id.
- Lighthouse uses the desktop preset, because the web app is the desktop channel. Reports go to `apps/web/lighthouse-report/`, which is git-ignored.

### Phase 9 — Hardening, deploy & docs (plan)

Ordered so each step leaves the repo green; the steps marked **human** need resources only the human can provide.

1. **Observability:** Prometheus multiprocess mode for gunicorn workers. Add the spec metrics that are still missing: `risk_score_latency_seconds`, `assistant_latency_seconds`, `recommendations_served_total`. Add an `obs` compose profile (Prometheus, Alertmanager, Grafana) with 5 provisioned dashboards. The 9 SPEC §21 alert rules each link to a runbook in `docs/ops/runbooks/`.
2. **Performance:** k6 suites in `tests/load/*.js` (read APIs, transfers, risk, recommendations, collect, 200 concurrent sessions, 2-replica scaling), run with the `grafana/k6` image (`make load`). Results go to `docs/testing/performance-report.md`. Speed up `pbip-risk-seed` with Redis pipelining. Re-measure UC09-AC2.
3. **Resilience:** `tests/resilience/` with scripted container stop/start: risk-engine outage (fail-safe, no data loss), Redis restart (consumers resume, outbox drains), mock-network timeouts.
4. **Security:** `make security` (Semgrep, bandit, pip-audit, pnpm audit, gitleaks, Trivy, authz/IDOR suites) and a ZAP baseline against :8000. Fix every high/critical finding. Docs in `docs/security/`: threat model, ASVS checklist, LLM risks, authz matrix, regulatory alignment.
5. **CI/CD:** extend `ci.yml` (JS gates, client-diff check, coverage gates, image scan, SBOM, e2e subset, ZAP), add `deploy.yml` (tag → SSH → pull → migrate → rolling up → smoke → rollback) and `nightly.yml`, plus pre-commit hooks.
6. **Deployment:** `docker-compose.prod.yml` (signed GHCR images, resource limits, no dev tools), Caddy TLS, `infra/deploy/setup-vm.sh`, `backup.sh`/`restore.sh`, and a restore drill run locally and timed. **Human:** a VM, a DNS name and a GitHub remote are needed for the deployed URL, GHCR push and cosign signing.
7. **Demo:** `make demo-reset | demo-ato | demo-scam`, `docs/demo-script.md`.
8. **Docs (SPEC §25):** README quick start, HLD (C4 in Mermaid), LLD per service, sequence diagrams, state machines, ER and data dictionary, event catalogue, Redoc HTML, the remaining ADRs, operational guides and user manuals with Playwright screenshots.
9. **Final checklist (SPEC §28):** coverage thresholds, reconciliation and audit-chain verification on the full dataset, fresh-clone run.

### Phase 9 — results (2026-11-08)

**Delivered:**
- **Observability:**
  - gunicorn multiprocess metrics; workers now serve `/metrics` on :9100 (they exposed nothing before);
  - an `obs` profile with Prometheus, Alertmanager (to Mailpit) and Grafana, with 5 generated dashboards;
  - 9 SPEC §21 alerts, with promtool unit tests (`make obs-check`) and 9 runbooks;
  - consistency tests: every alert has a runbook, dashboards match their generator, and every queried metric exists.
- **Load:** k6 suites (`make load`) with paced MFA sign-in of up to 200 customers. Results are in `docs/testing/performance-report.md`:
  - read APIs p95 47 ms ✅;
  - recommendations p95 23–29 ms ✅;
  - collect p95 33 ms ✅;
  - concurrency 0 errors at 100 sessions ✅;
  - risk p99, transfer throughput and 200 sessions are ❌ or ⚠️ on this laptop (see "Blocked / deferred").
- **Resilience:** `make resilience` passes 3 of 3:
  - risk outage → fail-safe, then deferred scoring;
  - Redis restart while an event waits in the outbox → it drains, and the consumer records the transfer;
  - network timeout → reversed and the funds returned.
- **Security:**
  - `make security` and `make zap`;
  - docs in `docs/security/`: threat model, ASVS L2 checklist, LLM risks (OWASP LLM Top 10 2025), a generated and CI-checked authz matrix (83 routes), regulatory alignment, and exceptions.
  - Final scans: bandit 0 high (6 reviewed mediums marked `# nosec`), pip-audit 0, pnpm audit 0 high/critical (2 documented extract-zip exceptions with no fix available), Semgrep 0, gitleaks 0, Trivy 0 fixable HIGH/CRITICAL in all 5 images.
- **CI/CD:**
  - `ci.yml`: JS gates, client-drift and authz-matrix checks, obs-check, coverage, Trivy + SBOM, signing on main, and a stack e2e + ZAP stage;
  - `deploy.yml`: release tags, cosign verification, SSH deploy with rollback;
  - `nightly.yml`.
- **Deployment:**
  - a production compose overlay (only Caddy publishes ports);
  - a Caddyfile with TLS + HSTS (admin console blocked);
  - `setup-vm.sh`, `deploy.sh`, `backup.sh` and `restore.sh`.
  - Restore drill: 88 MB dump, backup 23 s, restore 29 s total, integrity checks passed.
- **Demo:** `make demo-reset | demo-ato | demo-scam` (all three verified) and `docs/demo-script.md`.
- **Docs:**
  - README (≤ 5-command quick start, architecture, demo accounts);
  - HLD (C4 + 5 sequences);
  - state machines and an event catalogue, both generated from code or contracts and tested for staleness;
  - deployment, configuration, support, runbooks, backup/restore and incident template.
- **Coverage:**
  - Python 84.5% overall and 84.5% for domain/application code (gate: `fail_under = 80`);
  - TypeScript about 75% overall (web 71%, ui 97%, api-client 98%, analytics-sdk 80%), with per-package thresholds.
  - Page tests render all 17 routes with hand-written fixtures.

**Bugs found and fixed:**
- **Users were logged out by concurrent token refresh** (BFF). Keycloak rotates refresh tokens. When a page's parallel requests hit the refresh window, one refresh won, the rest failed, and the session was deleted. It now uses a single-flight refresh under a Redis lock, with a regression test reproducing six concurrent requests.
- **Every route on an included router was labelled `unknown` in metrics**, which broke the per-route dashboards and the confirm-latency alert. It now uses `scope["route"]`, with a test.
- **The Transactions page loaded forever when accounts failed.** It now shows the error, or an empty state.
- **MarkdownLite (assistant answers) allowed `//host` links**, which are protocol-relative and point to another site. They are now refused, with a test.
- **The BFF decoded the ID token a second time without verification.** It now uses the verified claims (Semgrep).
- **Ten emitted event types had no contract.** Added `fraud.json` and `risk.json` plus `SendExternalPayment`. A new test fails if code emits an uncontracted event.
- **The consent-history contract was untyped**, which hid a field-name mismatch. It is now typed.
- **Vulnerable dependencies:**
  - Vitest 2 → 3 and tinypool ≥ 2.1.2 (critical);
  - zod 3 → 4.6.6;
  - Vite ≥ 6.4.4;
  - basic-ftp override.
- **Base images were missing OS security updates** (49 HIGH + 7 CRITICAL in each Python image). Updates are now applied at build time.
- **Load-harness issues:** session expiry during paced logins, and a missing per-session OTP isolation.

**Documentation completed after the first Phase 9 pass (2026-11-08):**
- LLD for every service ([lld.md](architecture/lld.md)), generated ER diagrams and data dictionary for all 64 tables in 7 schemas (the `fraud_ops` schema was missing from my first generator run), and ADRs 0012–0018 (LightGBM + calibration, rules DSL, shadow deployment, pgvector, the LLM provider port, the fail-safe policy, recommendation scoring).
- Requirements and user stories, generated from SPEC §6 with a staleness test, and the actor-to-use-case matrix.
- Customer and staff manuals with 16 Playwright screenshots (`make docs-screenshots`); labels in the manuals were checked against the UI strings, which caught four wrong labels.
- `make docs` regenerates every generated document.
- Corrected while documenting: the SLA-breach description (an alert moves to the supervisor's queue; its priority is not raised) and the recommendation scoring (affinity is scaled by the segment's best product, with weights per product family).

### Hosting change — Vercel + Oracle free VM (2026-11-08)
- Chosen after confirming that Vercel + Render cannot be free for this stack (see ADR 0019 for the numbers and sources).
- **Added:** `vercel.json` (placeholder hosts) with `tools/vercel_config.py` and `make vercel-config`; the production compose overlay without nginx (images built on the VM, internal ports on loopback); Caddy routes for `api.`, `auth.`, `mail.`, `grafana.`; `make-env.sh` (generates every secret, refuses to overwrite keys); `setup-vm.sh` for Oracle Ubuntu arm64 (instance firewall, Docker, uv, nightly backup); `deploy.sh` (build on host, migrate, rolling restart, smoke, rollback); a blackbox config that probes the app and its path to the BFF.
- **Fixed on the way:** the BFF's per-IP login limit trusted a client-supplied `X-Forwarded-For` (nginx appended to it) and, behind Caddy, would have seen every user as one address. A `CLIENT_IP_HEADER` setting now selects a header the outer proxy overwrites, nginx sets the real peer, and a missing header falls back to the socket peer (tested). `pbip-risk-seed` now reads the HMAC key from the env file instead of the dev default, so a seeded production stack matches the services.
- **Verified here:** the compose overlay merges and exposes only ports 80 and 443 publicly; every third-party image has an arm64 build; the Vercel build command produces the bundle without the dev OTP inbox; `make-env.sh` output is read by Compose and make; the blackbox config validates; lint, types and the unit tests pass.
- **arm64:** the risk-engine and intelligence images build for linux/arm64 under emulation and their native libraries load and work there (LightGBM trained and predicted inside the first; ONNX runtime and fastembed import inside the second). The payments-core and bff images are pure Python on the same lockfile and base image and were not built for arm64.
- **Not verified:** anything on Oracle, Vercel or Let's Encrypt; Server-Sent Events through Vercel's proxy; the unit-test and e2e suites on arm64.
- **Residual risks added to the threat model:** the `api.` host is reachable without Vercel (so the per-IP login limit can be evaded; the Keycloak lockout and sessions still apply), a third party terminates browser TLS, and the free VM can be reclaimed.

### Hosting change — Vercel + Render (2026-11-08)
- **Status:** kept as a paid alternative only (about $135 a month); the owner has no budget, so ADR 0021 returns to the free Oracle VM + Vercel route. The VM scripts, Caddy, the production compose overlay, the deploy workflow and blackbox probes were restored from git. Local development is unchanged.
- **Added:** `render.yaml` (11 services, database, Key Value, three env-var groups); fixed-package Dockerfiles generated per service; `keycloak.Dockerfile` (realm baked in, pre-built) and `mailpit.Dockerfile`; `infra/render/entrypoint.py`, `bootstrap_db.py`, `keycloak-entrypoint.sh`; `make seed-hosted`; `vercel.json` now takes the two Render URLs; ADR 0020 and a rewritten deployment guide with environment tables and the cookie, redirect, CORS and HTTPS design.
- **BFF:** refuses state-changing requests from another `Origin` (defence in depth next to CSRF; there is no CORS), configurable via `EXTRA_ALLOWED_ORIGINS`.
- **Verified locally:** the Render glue and the database bootstrap against a throwaway pgvector Postgres (6 tests, including passwords with `/ + = ' "`, repeat runs and rotation); the Keycloak image starts from its entrypoint against a bootstrapped database, imports the realm, issues the expected issuer and allows the Vercel URL for sign-in and sign-out; the generated Dockerfiles build and run the entrypoint; the blueprint is checked for wiring, plans, secrets, public surface, connection budget (100) and stated cost (10 tests).
- **Not verified:** everything that needs Render or Vercel itself.

### Hosting change — back to Vercel + Oracle free VM (2026-11-08, ADR 0021)
- **Why:** the owner cannot spend any money; Render for this stack is about $135 a month.
- **Restored:** `infra/deploy/{setup-vm,deploy,make-env}.sh`, `Caddyfile`, `docker-compose.prod.yml`, the deploy workflow, blackbox and prod Prometheus template, and the VM versions of the deployment guide, runbooks, backup guide, threat model and ASVS notes.
- **Kept from the Render work:** the BFF `Origin` check, `CLIENT_IP_HEADER`, seeders' env-file options, and `vercel_config.py` (now `--domain` or `--api/--auth`). `render.yaml` stays as an unused paid option.
- **Needed from the owner:** GitHub repo, Oracle Always Free ARM VM (Ubuntu 22.04, ports 80/443 open, SSH key, public IP), Vercel Hobby account.
- **Not verified:** anything on Oracle or Vercel.

### Hosting change — your PC + Cloudflare quick tunnel + Vercel (2026-11-08, ADR 0022)
- **Why:** the owner prefers to run the backend on their Windows PC; the app is a college demo, so 24/7 availability is not required. Everything stays free.
- **Added:** `tools/tunnel_demo.py` (`env`, `check`, `up`, `seed`, `start`, `down`), `infra/compose/docker-compose.tunnel.yml`, `infra/tunnel/Caddyfile`, `.vercelignore`; `vercel_config.py --kc-same-origin` (Keycloak under `/kc` on the Vercel origin so the OIDC issuer does not depend on the changing tunnel address); a 3-second polling fallback for the transfer status (quick tunnels do not support SSE); Keycloak's internal URLs in the base compose file now use `KC_PATH` (empty by default).
- **Verified locally:** the overlay builds and starts all services healthy with Keycloak at `/kc` (including its health check); through the proxy `/auth/me` is 401, the OIDC discovery issuer is `https://<app>/kc/realms/aurora`, `/auth/login` redirects there, and `/kc/admin` and `/kc/realms/master` return 404.
- **Not verified:** Vercel, the tunnel, SSE/streaming through either, and sign-in end to end through the Vercel proxy (issue to watch: cookies and redirects on `/kc`).
- **One-command workflow (same day):** `demo-start.bat` / `scripts/demo-start.ps1` (starts Docker Desktop, waits, checks prerequisites, runs `tunnel_demo.py start`), `demo-stop.bat` (stops the tunnel and containers, data kept), `tunnel_demo.py verify`, `docs/ops/demo-checklist.md`. `start` skips the Vercel redeploy if Vercel already points at the tunnel's address.
- **Verified locally with `tools/demo_verify.py --local`** (pretends to be the Vercel host and sends it to the PC's proxy, against the freshly seeded demo stack): sign-in with password + TOTP through Keycloak under `/kc`, session cookie and CSRF token, API call, cross-origin POST refused (403), missing CSRF header refused (403), `/kc/admin` 404, no CORS headers, a payment through the risk engine (STEP_UP, questionnaire, OTP read from Mailpit, COMPLETED), status by polling, the event stream (live locally), and the assistant: 10/10 checks.
- **Seed on the demo stack:** 1,000 customers, 212 Keycloak users, fraud model trained and gated (recall at 2% FPR 1.0, PR-AUC 0.98); about 30 minutes on this laptop while other work was running.
- **Not verified:** a real `cloudflared` quick tunnel (not installed here), Vercel itself, the 120 s Vercel proxy limit, and whether the quick tunnel buffers streams (the transfer page polls every 3 s either way; the assistant would deliver its answer in one piece). The only assistant fallback is that buffered streams still complete; there is no polling for it because it is a POST stream.

### Vercel project linked (2026-11-08)
- **`vercel link` failed** with "installCommand, buildCommand, outputDirectory cannot be used with services": a root `render.yaml` declared `aurora-bff`, `aurora-keycloak`, `aurora-mailpit`, which Vercel read as services. Moved to `infra/render/render.yaml` (paths inside are repo-root relative, so unchanged); a test now guards against a root `render.yaml` and any `services` key in `vercel.json`.
- **Windows:** the Vercel CLI needs symlinks (EPERM otherwise). Turn on Developer Mode (or run PowerShell as administrator) and clear `%LOCALAPPDATA%\com.vercel.cli\Cache`.
- **Project:** `barclays_aura` on team `tadagedigvijay-1164`. Vercel dropped the underscore: production address **https://barclaysaura.vercel.app** (public, HTTP 200; the placeholder static site was deployed once to learn the address). `.vercel/` is git-ignored.
- **Backend rebuilt for that address:** `.env.tunnel` regenerated, the old demo volumes removed (synthetic data only), `tunnel_demo.py seed` run. Loaded: 1,000 customers, 212 Keycloak users, ledger, fraud model (recall at 2% FPR 1.0), customer profiles and recommendations.
- **Blocked / deferred:** the last seed step, `index-kb`, hung on the model download inside the container while Docker was overloaded (host had 1.8 GB free); Docker Desktop then had to be restarted. Remaining: Docker back up, `make index-kb` (needs internet once, caches MiniLM in the `models` volume), then `demo-start.bat` and `demo_verify.py` against the real address.
- **Launcher:** `scripts/demo-start.ps1` now also looks in `Program Files (x86)\cloudflared` (winget installs it there, not on PATH).
- **First real run (2026-11-08):** after a Windows restart Docker came back with the seeded volumes intact; `index-kb` finished (18 documents) once Docker was healthy. `tunnel_demo.py start` opened a quick tunnel, deployed `vercel.json` to https://barclaysaura.vercel.app, and `tools/demo_verify.py --app https://barclaysaura.vercel.app` passed **10/10** through Vercel -> tunnel -> Caddy -> BFF/Keycloak: password + TOTP sign-in under `/kc`, session cookie and CSRF, API call, cross-origin and missing-CSRF refusals, admin console and master realm 404, no CORS headers, a payment with its OTP from Mailpit (COMPLETED), polling to a final state, the assistant, and the event stream delivered live (first data under 3 s).
- **Check fixed:** the admin-console probe used a trailing slash, which Vercel (`trailingSlash: false`) redirects with a 308 before the request reaches Caddy; it now probes without the slash and also checks `/kc/realms/master`.
- **Still not tried:** a human signing in with a real browser (the check replays the same redirects with an HTTP client), the 120 s Vercel proxy limit on a long assistant answer, and another network (college Wi-Fi may block `trycloudflare.com`).
- **Tunnel dropped (Cloudflare error 1033/530)** about 30 minutes after the first run: `cloudflared` stayed alive but lost its Cloudflare connection. `tunnel_demo.py start` now runs the tunnel over `--protocol http2` and checks it every 20 s; after three misses it opens a new tunnel and redeploys Vercel automatically (about 2 minutes of downtime). Verified by restarting: 10/10 again on the new address.

### UI refresh and sign-in fix (2026-11-08, ADR 0023)
- **Sign-in:** a repeated `/auth/callback` from someone with a live session now redirects to the app instead of showing a 401 JSON page (BFF test added; the 21 BFF tests pass).
- **UI:** new theme layer in `packages/ui/src/tokens.css`, icons and brand mark in `packages/ui/src/icons.tsx`, `AppShell` variants, icon navigation, user chip, hero balance card; staff area uses a dark rail. Checked with screenshots of the customer home, transfer page and staff fraud page; web 24/24 and ui 22/22 tests, eslint, prettier and `tsc` clean. ADR 0011 settled.
- **Not re-run:** the Playwright e2e and axe suites (need the dev stack), and the manual screenshots under `docs/manual/img` still show the old look.
- **Sign-in theme and assistant polish (2026-11-08):** Aurora login theme for Keycloak (live realm switched with `kcadm`), calmer error boxes, assistant welcome state. Redeployed; `demo_verify` 10/10 with the new theme; ui tests 22/22, eslint and prettier clean.
- **Hosted model (2026-11-08):** assistant runs on Google AI Studio `gemini-3.5-flash` through the OpenAI-compatible adapter. Two fixes: the adapter now passes Gemini 3's `thought_signature` (`extra_content`) back with function calls (Google returned 400 otherwise; unit test added) and the provider timeout is 60 s (was 20 s; thinking models timed out). Verified through https://barclaysaura.vercel.app: balance, last-month spend and loan affordability answered from tool data in 3.5-5.3 s; `demo_verify` 10/10. The key lives only in the git-ignored `.env.tunnel`. Not run: `make eval-assistant` (golden and attack suites) against this model.
- **Hosted-model eval could not finish (2026-11-08):** the AI Studio free tier allows 20 requests per day per model (`GenerateRequestsPerDayPerProjectPerModel-FreeTier`), spent by testing, so `eval all` and `eval attacks` stopped on 429. The adapter now retries 429/5xx with back-off but not a daily quota (test added; 172 intelligence tests). The demo is back on `LLM_PROVIDER=fake`; switch to Gemini only for the presentation. The golden and attack suites still pass with the fake provider (CI); they have not been run against Gemini. Needs: a key with more quota (or billing) and a fresh day.
- **Confirmed by the owner in a real browser (2026-11-08):** sign-in with password + TOTP, and a payment confirmed with the emailed OTP from Mailpit, on https://barclaysaura.vercel.app. This closes the "human sign-in / payment" gap listed earlier.
- **"missing or invalid CSRF token" in the browser (2026-11-08):** the BFF log showed 403s on every write from the owner's browser (transfers, payees, loans, assistant). Likely cause (not reproduced): a tab keeps the CSRF token it loaded with `/auth/me` (cached up to 5 min), and signing in again elsewhere (also the double sign-in callback) gives the session a new token. The API client now refreshes the token via `/auth/me` and replays the refused write once, keeping the same `Idempotency-Key` (`setCsrfRefresher`; two tests: stale token refreshed and replayed; other 403s not retried). Deployed.
- **Assistant "unavailable" after the CSRF fix (2026-11-08):** the intelligence container was still on Gemini (a late background `up --build` started before the switch recreated it from the old env), so it hit Google's daily quota (429). Recreated with `LLM_PROVIDER=fake`; answers work again. Lesson: after changing `.env.tunnel`, check `docker exec pbipdemo-intelligence-1 env | grep LLM_PROVIDER`.
