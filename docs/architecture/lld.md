# Low-level design

One section per deployable. For the context and container views see [hld.md](hld.md), for tables [data-dictionary.md](data-dictionary.md) and for events [event-catalogue.md](event-catalogue.md).

**Conventions common to the three Python services** (CLAUDE.md rules 1–9, enforced by `.importlinter`):
- **Layering:** `api → application → domain ← infrastructure`.
  - The domain is pure Python: no FastAPI, SQLAlchemy or Redis imports.
  - `application` holds use cases (`service.py`), `infrastructure` holds repositories and gateways that implement the domain's ports, and `api` holds routers and request/response models.
- **Dependency injection:** a `Container` is built in `bootstrap.py`; FastAPI gets it through `Depends`. There are no globals except settings.
- **Transactions:** each use case runs in one unit of work. State change, audit event and outbox rows commit together, so an event exists if and only if its change does.
- **Errors:** domain exceptions carry a stable `code` and are mapped centrally to RFC 9457 problem+json. Clients never see stack traces; they get a `trace_id`.
- **Time:** an injectable `Clock` everywhere; UTC stored, IST displayed.

---

## payments_core (port 8001)

A modular monolith (ADR 0001). Modules talk only through each other's `service.py`.

| Module | Responsibility | Key rules |
|---|---|---|
| `ledger` | Double-entry journals; `LedgerService.post`, `HoldService` | Balances change only here; journals and entries are insert-only (revoked at the database); a journal's DR and CR must be equal; balance rows are locked in ascending id order |
| `accounts` | Accounts, balances, history, CSV export, financial summary | Every query scoped to the caller; others' objects → 404 |
| `payees` | Add with name check, OTP confirm, cooling, delete | Account number encrypted + keyed hash; 20 name checks/hour; `Idempotency-Key` |
| `auth_challenges` | OTPs bound to action, amount and payee | Code stored as HMAC with a pepper; 5 min, 3 attempts, single use |
| `transfers` | Transfer state machine, fees, limits, risk call, network | See [state-machines.md](state-machines.md); fee ₹2.50 / ₹5 + 18% GST (half-even) |
| `fraud_ops` | Alerts, cases, SLAs, customer response, actions, approvals | Maker ≠ checker for reimbursement and closing above ₹1,00,000; "Not me" freezes outgoing payments |
| `notifications` | In-app and email notices | Email through the SMTP gateway (Mailpit in dev) |
| `audit` | Hash-chained audit trail | One writer consumes `audit.events`, so the chain stays linear; `POST /v1/ops/audit/verify` |
| `reconciliation` | Journal balance, balance = Σ entries, no negative, settlement match | Runs every 6 h and on demand (`workers reconcile`) |
| `idempotency` | Replay of money-movement, payee-add and case actions | Same key + same body → stored response; different body → 409 |
| `mock_network` | Stands in for an external bank | Planned outcomes SETTLED / REJECTED / TIMEOUT; HMAC-signed callbacks |

**Risk integration** (`infrastructure/risk_client.py`): HTTP call with a 150 ms timeout and a circuit breaker (opens after 5 failures in 30 s, half-opens after 15 s). Any failure applies the fail-safe policy and records `decision_source = FAILSAFE`. It never fails open on money.

**Workers** (`python -m payments_core.workers`):

| Job | Does |
|---|---|
| `outbox-relay` | Publishes outbox rows to Redis Streams in order; exposes lag and pending gauges |
| `audit-writer` | Consumes `audit.events` and appends to the chain |
| `network-sender` | Consumes `payments.commands` (`SendExternalPayment`) and submits to the network |
| `network-settlement` | Delivers the mock network's signed callbacks |
| `alert-raiser` | Consumes `payments.transfers` and `risk.assessments`; raises alerts and opens cases |
| `scheduler` | Leader-elected: reconciliation (6 h), payee activation (60 s), network timeouts (5 s), alert SLA check (60 s) |
| `reconcile` | One-shot reconciliation; exit 1 on any break |

---

## risk_engine (port 8002)

| Module | Responsibility |
|---|---|
| `domain/rules.py` | The rules DSL: a JSON condition tree (`all` / `any` / `not` / `feature op value`), validated by a Pydantic schema and evaluated without `eval` |
| `domain/scoring.py` | Combines the rule score and the calibrated ML score into 0–1000, maps it to a band, applies hard floors, and builds reason codes |
| `application/scoring.py` | `ScoringService.score`: online features → rules → champion model → shadow challenger → stored assessment (features snapshot + versions) |
| `application/governance.py` | Rule lifecycle DRAFT → PENDING_APPROVAL → ACTIVE → RETIRED; backtests; ruleset activation and rollback; model promotion; all maker-checker |
| `infrastructure/models.py`, `model_registry.py` | LightGBM load, calibration, SHAP explanations; MLflow registry; hot reload every 15 s |
| `infrastructure/drift.py` | PSI per feature and for the score; `feature_psi` and `score_psi` gauges |
| `infrastructure/repositories.py` | Online feature store (Redis) and assessments (Postgres) |

**Decisions are reproducible:** the assessment stores the feature snapshot, ruleset version and model version. The shadow challenger is scored and stored but never decides. Features are computed by the shared `pbip_features` library, so training and serving use the same code (feature parity test).

**Workers:** `consumers` (five streams, group `risk-features`) update online features from transfers, ledger, payees, logins and case outcomes. `jobs` hot-reloads models, runs the daily drift report, and scores fail-safe ALLOW decisions after the fact. `drift` runs the report once.

---

## intelligence (port 8003)

| Module | Responsibility |
|---|---|
| `domain/collect.py` | Allow-list validation of clickstream events and properties (anything else is dropped) |
| `domain/profile.py`, `segments.py` | Behaviour features, health score (3 factors), KMeans segments with readable names |
| `domain/recommend.py` | Eligibility and suitability filters, then score = affinity × segment lift, with a reason per item |
| `domain/loans.py`, `investing.py` | EMI and amortisation (integer arithmetic, half-even), FOIR eligibility; risk-profile scoring and allocation bands |
| `application/service.py` | Consent, collection (only with ANALYTICS consent), insights, products, loans, risk profile, recommendations (cached with a TTL), privacy export |
| `application/analytics.py` | Staff dashboards over the SQL views (`v_daily_engagement`, `v_transfer_funnel`, …) |
| `assistant/` | The AI assistant (below) |

**Workers:**
- **Consumers:** `intel-facts` (ledger → `txn_facts`), `intel-funnel` (transfers → `transfer_facts`), `intel-flags` (case outcomes → flags).
- **Jobs:**
  - every 30 s: refresh the profiles of customers whose data changed;
  - hourly: purge data of withdrawn consents;
  - every 6 h: purge assistant conversations past their 90-day retention;
  - nightly: segmentation, profiles and recommendations (`python -m intelligence.workers nightly` runs it once).

### Assistant (`intelligence/assistant`)

Layers (import-linter): `api → evals → orchestrator → tools → adapters → guard`; the guardrails are pure.

| File | Role |
|---|---|
| `guard.py` | PII redaction, injection heuristics, money-movement refusal, **grounding** (every number must appear in tool results or the user's message), disclaimers |
| `tools.py` | 8 read-only tools; arguments never include a customer or account id |
| `core_client.py` | Calls payments_core with the **session's** customer token |
| `orchestrator.py` | Turn loop (≤ 4 tool calls, 20 s), verify-then-stream SSE, persistence (redacted), metrics |
| `providers.py` | `Fake`, Anthropic (official SDK), OpenAI-compatible; selected by `LLM_PROVIDER` |
| `kb.py`, `store.py` | Knowledge-base chunks in pgvector (MiniLM via fastembed, lazy) and conversation storage |
| `evals.py` | The 50 golden and 20 attack cases |

---

## bff (port 8080)

The browser's only entry point (ADR 0005). It holds the tokens; the browser holds only a cookie.

| Module | Responsibility |
|---|---|
| `oidc.py` | Authorisation-code flow with PKCE; verifies the ID token (audience, nonce) and the access token; refresh; back-channel logout |
| `sessions.py` | Redis sessions: `__Host-aurora_sid`, idle 15 min / absolute 8 h, single-flight refresh lock |
| `app.py` | `/auth/*`, session + CSRF enforcement, the `/api` proxy (allow-list match → role check → rate limits → upstream call → response), security headers, SSE passthrough |
| `routes.py` | The allow-list (83 routes) with roles, upstream path and rate limits; unlisted → 404. See [authz-matrix.md](../security/authz-matrix.md) |
| `ratelimit.py` | Token buckets per session (default 300/min; transfers 10/min; payee add 5/h; assistant 20/min and 100/day; login 20/min per IP) |
| `login_events.py`, `keycloak_events.py` | Publish sign-in and device events (`identity.logins`) with a truncated IP |

---

## Web edge and the React app

- **Local:** nginx (:8000) serves the Vite build, proxies `/api` and `/auth` to the BFF (SSE unbuffered) and sets the CSP and other security headers.
- **Hosted ([ADR 0020](../adr/0020-vercel-and-render.md)):** Vercel serves the same build. `vercel.json` rewrites `/api/*` and `/auth/*` to the BFF on Render (`tools/vercel_config.py` fills in the URLs) and carries the same security headers. The browser still sees one origin, so the session cookie and CSRF work unchanged, and there is no CORS. The BFF reads the client address from `x-vercel-forwarded-for` (`CLIENT_IP_HEADER`) and refuses state-changing requests from any other `Origin`. On Render the services are wired by `render.yaml`, with `infra/render/entrypoint.py` building URLs at start and `infra/render/bootstrap_db.py` creating roles and schemas.
- **`packages/api-client`** is generated from the OpenAPI contracts. Middleware maps service paths to BFF paths and adds the CSRF header to mutations.
- **`packages/ui`** holds design tokens and accessible components; **`packages/analytics-sdk`** is the consent-gated, allow-listed collector.
- **`apps/web`:** the customer area (`/app`) and the staff area (`/ops`, navigation filtered by role). Server state lives in TanStack Query, forms use React Hook Form with Zod, and charts load ECharts lazily (each has a table view).
