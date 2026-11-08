# Threat model

**Scope:** PBIP, the simulated retail-banking platform of the fictional "Aurora Bank". It covers the web app (`/app` customer, `/ops` staff), the BFF, `payments_core`, `risk_engine`, `intelligence` (including the AI assistant), workers, Postgres, Redis, Keycloak and the mock payment network. All data is synthetic.

**Method:** STRIDE per trust boundary. Each threat lists its mitigations with evidence (code or tests). Residual risks are at the end. Review this document whenever a PR changes a boundary; the PR template asks for "threat-model impact".

## Assets

| Asset | Why it matters |
|---|---|
| Customer money (ledger balances, holds) | Direct financial loss |
| Credentials, MFA factors, BFF sessions | Account takeover |
| PII (account numbers, contact data) | Privacy harm; regulatory exposure (DPDP) |
| Fraud decisions, rules, models | Tampering lets fraud through or blocks customers |
| Audit trail | Accountability; investigations |
| Staff privileges (analyst, supervisor, compliance, data) | Insider misuse |

## Trust boundaries and data flow

```mermaid
flowchart LR
  B[Browser] -- "HTTPS, cookie __Host-aurora_sid, CSRF header" --> W["Vercel (hosted) or nginx (local)<br/>static app + /api, /auth proxy"]
  W -- "HTTPS to the BFF on Render (hosted)" --> BFF
  B -- "OIDC login (password + TOTP)" --> KC[Keycloak]
  BFF -- "user access token (server-side only)" --> PC[payments_core]
  BFF --> RE[risk_engine]
  BFF --> IN[intelligence]
  PC -- "service token, 150 ms timeout" --> RE
  IN -- "customer-scoped token" --> PC
  PC & RE & IN -- "transactional outbox" --> R[(Redis Streams)]
  PC & RE & IN --> PG[(Postgres, schema per service)]
  PC -- "submit" --> NET[mock payment network]
  NET -- "HMAC-signed callback" --> PC
  IN -- "redacted prompt, read-only tools" --> LLM[LLM provider]
```

Boundaries:
- **TB1:** browser ↔ edge (Vercel when hosted, nginx locally).
- **TB1b (hosted only):** Vercel's proxy ↔ the BFF's public `onrender.com` address. Render terminates TLS; the host name is discoverable, so the BFF must not trust anything about this hop beyond what it verifies itself.
- **TB2:** edge/BFF ↔ services.
- **TB3:** service ↔ service.
- **TB4:** services ↔ data stores.
- **TB5:** platform ↔ payment network.
- **TB6:** platform ↔ LLM provider.
- **TB7:** staff ↔ ops functions (insider).

## Threats and mitigations

### TB1 Browser ↔ edge

| STRIDE | Threat | Mitigation | Evidence |
|---|---|---|---|
| S | Credential stuffing / password guessing | Keycloak brute-force protection; password policy (length ≥ 12, history 5); mandatory TOTP; BFF login rate limit (20/min) | `infra/keycloak/aurora-realm.json`; `bff/ratelimit.py` |
| S | Session hijack via XSS or token theft | No tokens in the browser. Session cookie `__Host-aurora_sid` is HttpOnly, Secure, SameSite=Strict. CSP `script-src 'self'`. Idle timeout 15 min, absolute 8 h. | `bff/sessions.py`; `infra/nginx/default.conf`; BFF session tests |
| T | CSRF on money movement | SameSite=Strict, plus a per-session CSRF token required on every mutation | BFF CSRF tests (`services/bff/tests`) |
| T | Replay or double submit of payments | `Idempotency-Key` required on money movement, payee adds and case actions. Same key + different body → 409. | `test_transfers.py::test_50_concurrent_creates_same_key` (UC04-AC1) |
| I | Clickjacking; referrer leaks | `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `Referrer-Policy: no-referrer` | `vercel.json` headers (hosted), nginx config (local); test: `test_vercel_config.py` |
| I | PII in analytics | SDK allow-lists events and keys; the collector re-validates and drops anything else; nothing is stored without ANALYTICS consent | `packages/analytics-sdk` tests; `test_collect_privacy.py` |
| D | Request floods | Per-session token buckets (default 300/min; transfers 10/min; assistant 20/min and 100/day) | `bff/ratelimit.py` |
| S / D | A forged `X-Forwarded-For` evades the per-IP login limit | The BFF reads the client address from a header the outermost proxy overwrites (`CLIENT_IP_HEADER`: `x-vercel-forwarded-for` when hosted); nginx sets `X-Forwarded-For` to the real peer locally; if the configured header is missing the socket peer is used. The password defence itself is Keycloak's brute-force lockout, independent of this limit. | `test_client_ip_uses_the_header_the_trusted_proxy_overwrites` |

### TB2 BFF ↔ services, and TB7 staff ↔ ops

| STRIDE | Threat | Mitigation | Evidence |
|---|---|---|---|
| E | Calling an endpoint the role should not reach | BFF allow-list with roles per route (unlisted → 404), **and** a second role check in the owning service | `docs/security/authz-matrix.md` (generated, CI-checked); authz suites |
| I | IDOR: reading another customer's account, transfer or case | Every query is scoped to the caller's principal; other people's objects return 404 (not 403) | IDOR suites in each service's `tests/integration` |
| E | Insider abuses analyst powers | Least privilege per role. Maker-checker (maker ≠ checker) for rule activation and rollback, model promotion, reimbursement and closure of cases above ₹1,00,000. Analysts cannot unfreeze. | `test_fraud_ops.py`; `test_governance.py` (UC09-AC6, UC10-AC4) |
| I | Staff browsing PII | Staff UIs show masked data (initials, last 4 digits). Revealing contact data needs a written reason, is rate-limited (30/h) and is audited. | `test_reveal_is_audited_and_customer_isolation` |
| R | Staff deny an action | Every state change is written to a hash-chained audit log; verification endpoint for compliance | `domain/audit/chain.py`; audit chain tests |

### TB3 Service ↔ service

| STRIDE | Threat | Mitigation | Evidence |
|---|---|---|---|
| S | Forged service calls | OAuth2 client-credentials JWTs with audience `pbip-services`, verified against Keycloak JWKS | `pbip_common` auth tests |
| D | Risk engine slow or down, blocking payments | 150 ms timeout and a circuit breaker. The fail-safe policy **never fails open**: small, known payees are allowed and scored later; larger amounts get STEP_UP; the largest get HOLD. | `tests/resilience` (risk outage); UC09-AC3 |
| T | Shadow (challenger) model affects decisions | The challenger's scores are stored only; decisions use champion + rules | UC09-AC7 tests |

### TB4 Services ↔ data stores

| STRIDE | Threat | Mitigation | Evidence |
|---|---|---|---|
| T | Balances changed outside the ledger | Balances change only via `LedgerService.post` / `HoldService` in one DB transaction; journals and entries are insert-only and must balance; balance rows are locked in ascending id order | Property tests; reconciliation; UC04-AC3/AC4 |
| I | Database dump exposes PII | Account numbers and contact data are encrypted with envelope encryption (AES-256-GCM; per-record DEK wrapped by a master key held in env, never in Git); equality lookups use HMAC | `pbip_common/crypto.py`; `test_account_numbers_encrypted_at_rest` (UC05-AC6) |
| E | One service reads another's tables | A Postgres schema per service (`payments`, `network`, `audit`, `risk`, `intel`, `assistant`). Services connect as a least-privilege application role with no DDL; migrations run as a separate migrator role. Journals, entries and audit events are insert-only **at the database level** (`REVOKE UPDATE, DELETE, TRUNCATE`). The services still share one application role: see residual risk 6. | `services/*/migrations` |
| R / T | Lost or duplicated events | Transactional outbox → Redis Streams; consumers are idempotent (`processed_events`), XACK after success, DLQ after 5 failures | Outbox/consumer integration tests; `tests/resilience` (Redis restart) |

### TB5 Platform ↔ payment network

| STRIDE | Threat | Mitigation | Evidence |
|---|---|---|---|
| S / T | Forged or replayed settlement callback | HMAC-SHA256 signature over the raw body, compared in constant time; only SETTLED or REJECTED is accepted. A replay is harmless: callbacks for unknown or already-final transfers are ignored, and the transfer row is locked while it is applied. There is no timestamp window (residual risk 7). | `api/payments.py::network_callback`; `on_network_result` |
| D | Network never answers | After 30 s the platform asks for the status, then reverses and returns the funds | `tests/resilience` (timeout); UC04-AC6 |

### TB6 Platform ↔ LLM provider

See [llm-risks.md](llm-risks.md). In summary:
- PII is redacted before every model call.
- The tools are read-only, and the customer id comes from the session, never from the model.
- Every number in an answer must be grounded in a tool result.
- Injection heuristics run on input, and a red-team eval suite checks the defences.

## Fraud-specific abuse cases

| Abuse case | Control |
|---|---|
| Account takeover, then a drain to a new payee | New-device rule (R012); payee cooling period with a value cap (UC05-AC3); OTP bound to amount + payee; "Not me" freezes outgoing payments within 5 s (UC10-AC1) |
| Authorised push-payment scam | Scam questionnaire on STEP_UP; a "yes" raises the payment to HOLD for analyst review |
| Mule accounts | Payee reports; BLOCK_PAYEE case action publishes `PayeeReported`; reported-account features |
| Evading rules by learning thresholds | ML score blended with rules; drift monitoring (PSI) with alert and runbook |

## Residual risks and assumptions

1. **No failover:** one database and one instance of each service in one Render region. Render Postgres has point-in-time recovery (3 days on the Hobby plan), so data loss is minutes rather than a day, but an outage lasts until Render recovers the instance. Accepted for a demo platform.
2. **Secrets live in Render's environment (generated by Render, visible to workspace members).** Acceptable at this scale. A real bank would use a managed KMS for the master key and limit who can read it.
3. **The mock network shares payments_core's process** (separate router and tables). A real network is external; the callback is still signature-verified.
4. **TOTP uses HMAC-SHA1:** the RFC 6238 default and what authenticator apps support. WebAuthn would be stronger.
5. **The LLM provider sees redacted prompts.** Use a provider with a no-retention agreement in production.
6. **One application database role for all services.** Schemas separate the data, and code layering plus import-linter keep each service on its own schema. However, a compromised service could read or modify another service's tables. The planned hardening is a role per service, each granted only its own schemas, with `pbip_app` revoked. This is tracked under "Blocked / deferred" in `docs/PROGRESS.md`.
7. **Callback signatures carry no timestamp.** Replays cannot change state, as shown above, but a timestamped signature with a 5-minute window would also bound replay traffic. A real scheme would add one.
8. **The BFF's `onrender.com` address is reachable without Vercel.** Anyone who learns it can call the BFF directly. Sessions, CSRF, roles, Keycloak's brute-force lockout and TLS all still apply, but a direct caller can forge `x-vercel-forwarded-for` and so evade the **per-IP login rate limit** (not the lockout). A shared secret added by Vercel is not possible with static rewrites. Mitigations if it matters: move the limit to the edge (Vercel firewall rules), or front the API with a gateway that can authenticate the proxy.
9. **Third-party edge.** Vercel terminates the browser's TLS and sees every `/api` and `/auth` request and response, including the session cookie. That is inherent to proxying through a hosting platform; the data is synthetic here, and a real bank would keep that hop under its own control.
10. **Keycloak's admin console is on its public URL** (protected by a generated admin password and Keycloak's brute-force lockout). Render's IP allow-lists for web services need a higher plan than the blueprint uses.
11. **The imported realm keeps `localhost` redirect URIs** for development. They are only usable by someone running a client on their own machine, but a stricter production realm would drop them.
