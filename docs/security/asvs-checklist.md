# OWASP ASVS checklist (v4.0.3, Level 2)

**Target:** ASVS Level 2, the level for applications handling sensitive data such as banking. This is a selection of the Level 2 requirements that apply to PBIP, each with its status and evidence.

**Status key:**
- ✅ Met, with evidence.
- 🟡 Partly met (see note).
- ➖ Not applicable.

Re-review this checklist when a PR changes authentication, sessions, access control or cryptography; the PR template asks for this.

## V1 Architecture

| ID | Requirement (summary) | Status | Evidence |
|---|---|---|---|
| 1.1.2 | Threat modelling for design changes | ✅ | [threat-model.md](threat-model.md); "threat-model impact" field in the PR template |
| 1.2.2 | Communications between components are authenticated | ✅ | Service-to-service OAuth2 client-credentials JWTs (audience-checked); HMAC-signed network callbacks |
| 1.4.1 | Trusted enforcement points for access control | ✅ | BFF allow-list plus checks in the owning service ([authz-matrix.md](authz-matrix.md)) |
| 1.5.1 | Input and output requirements defined | ✅ | OpenAPI contracts (`contracts/openapi`), strict Pydantic `extra="forbid"` |
| 1.6.1 | Explicit policy for cryptographic key management | 🟡 | The master key lives in the VM env file and is never in Git (deployment guide). A KMS is a residual risk in the threat model. |
| 1.14.6 | No unsupported or insecure client-side technologies | ✅ | React SPA only; no plugins |

## V2 Authentication

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 2.1.1 | Passwords of at least 12 characters | ✅ | Keycloak `passwordPolicy: length(12)` |
| 2.1.7 | Passwords checked against breached lists | 🟡 | Password history (5) is enforced. A breached-password check needs a Keycloak extension; not configured. |
| 2.2.1 | Anti-automation against credential attacks | ✅ | Keycloak brute-force protection; BFF login rate limit |
| 2.2.3 | Users notified of security events | ✅ | Security centre: new-device sign-ins, payee adds and freezes appear as alerts with "Was this you?" |
| 2.7.2 / 2.8.1 | Out-of-band and time-based OTPs expire | ✅ | TOTP period 30 s. Transaction OTPs expire after 5 min, allow 3 attempts, and are stored as HMAC (`domain/otp.py`). |
| 2.8.4 | OTP usable only once | ✅ | Challenge consumed on success (`auth_challenges` tests) |
| 2.9.x | MFA for all users | ✅ | TOTP is required for customers and staff (Keycloak required action) |

## V3 Session management

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 3.2.1 | New session token on authentication | ✅ | BFF creates a fresh random session id after OIDC login |
| 3.3.1 | Logout invalidates the session on the server | ✅ | `POST /auth/logout` deletes the session and revokes the refresh token at Keycloak (`test_logout_ends_session`) |
| 3.3.2 | Idle and absolute timeouts | ✅ | 15 min idle, 8 h absolute (`bff/settings.py`) |
| 3.4.1–3.4.4 | Cookies: Secure, HttpOnly, SameSite, `__Host-` prefix | ✅ | `__Host-aurora_sid; HttpOnly; Secure; SameSite=Strict` |
| 3.5.2 | No static API secrets or tokens in the browser | ✅ | No tokens in the browser (CLAUDE.md rule 5); access and refresh tokens are kept server-side |

## V4 Access control

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 4.1.1 | Enforced on a trusted server | ✅ | BFF and services; the UI only hides navigation |
| 4.1.3 | Least privilege | ✅ | Five roles; staff routes under `/api/ops` only ([authz-matrix.md](authz-matrix.md)). `tests/security/test_authz_matrix.py` calls every BFF route as every role: allowed roles pass, others get 403, anonymous gets 401 |
| 4.2.1 | Protection against IDOR | ✅ | Queries scoped to the caller; others' objects return 404 (IDOR suites) |
| 4.2.2 | CSRF protection | ✅ | SameSite=Strict plus a CSRF token header on every mutation (BFF tests) |
| 4.3.1 | Administrative interfaces use MFA | ✅ | Staff sign in with TOTP; ops actions need staff roles |
| 4.3.x | Separation of duties for sensitive operations | ✅ | Maker-checker for rule activation and rollback, model promotion, reimbursement and closure of high-value cases |

## V5 Validation, sanitisation and encoding

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 5.1.3 | Input validated with allow-lists | ✅ | Pydantic strict models with `extra="forbid"`; enum fields; analytics SDK and collector allow-lists |
| 5.1.4 | Structured data strongly typed | ✅ | Money as integer minor units + ISO currency (`pbip_common.money`) |
| 5.3.3 | Context-aware output encoding | ✅ | React escaping; `MarkdownLite` renders text nodes and in-app links only (`ui.test.tsx`) |
| 5.3.4 | Parameterised queries | ✅ | SQLAlchemy Core with bound parameters throughout; no string-built SQL |
| 5.5.x | Safe deserialisation | ✅ | JSON only, parsed into strict models |

## V6 Stored cryptography

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 6.1.1 | Regulated personal data encrypted at rest | ✅ | Account numbers and contact data use envelope encryption (`pbip_common/crypto.py`; UC05-AC6 test) |
| 6.2.2 | Industry-proven algorithms | ✅ | AES-256-GCM (Python `cryptography`); HMAC-SHA256 for lookup keys and OTP hashes |
| 6.2.5 | No insecure modes or padding | ✅ | AEAD only |
| 6.4.1 | Key management solution | 🟡 | Env-held master key that wraps per-record DEKs. A KMS or vault is a residual risk. |

## V7 Errors and logging

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 7.1.1 / 7.1.2 | No credentials, session ids or sensitive data in logs | ✅ | structlog processors mask PII; customer refs are pseudonymous; tokens are never logged |
| 7.2.x | Security events logged | ✅ | Hash-chained audit log for state changes; `security_events_total` |
| 7.3.3 | Logs protected from tampering | ✅ | Audit chain (prev_hash), insert-only at the database level; verification endpoint |
| 7.4.1 | Generic error messages with a reference id | ✅ | RFC 9457 problem+json with stable `code` and `trace_id`; no stack traces (verified in Phase 8: the UI shows the reference id) |

## V8 Data protection

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 8.1.1 | Sensitive data not cached | ✅ | `Cache-Control: no-store` on all BFF API responses |
| 8.2.2 | No sensitive data in browser storage | ✅ | ESLint bans `localStorage`; the analytics session id is random, in sessionStorage |
| 8.3.1 | Sensitive data not sent in URLs | ✅ | Ids only in paths; no PII in query strings |
| 8.3.2 | Users can manage and delete their data | ✅ | Privacy & consent page; assistant conversations deletable; analytics only with consent |
| 8.3.4 | Sensitive data identified and policy defined | ✅ | PII inventory in `docs/data` + CLAUDE.md rule 6 |

## V9 Communications

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 9.1.1 | TLS for all client connections | ✅ (VM) / ➖ (local) | Vercel serves the app over HTTPS with HSTS; Caddy terminates TLS for the `api.` and `auth.` hosts on the VM (automatic certificates; HSTS in `infra/deploy/Caddyfile`). Local development is plain HTTP on localhost. |
| 9.2.x | Internal connections | 🟡 | Services talk over the private Docker network without TLS; acceptable on a single host and documented in the deployment guide |

## V10 Malicious code

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 10.3.2 | Dependency integrity | ✅ | `uv.lock` and `pnpm-lock.yaml` committed; Dependabot; `pip-audit`, `pnpm audit`, Trivy (`make security`) |

## V11 Business logic

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 11.1.1 | Steps processed in order | ✅ | Transfer state machine (create → questionnaire → OTP → confirm), enforced server-side |
| 11.1.2 | Business limits | ✅ | Cooling-period cap, daily limits, rate limits per session |
| 11.1.4 | Anti-automation on high-value flows | ✅ | OTP bound to amount and payee; rate limits; risk scoring |
| 11.1.5 | Business-logic threats considered | ✅ | Fraud abuse cases in the threat model; risk engine with fail-safe policy |

## V12 Files

➖ No file uploads. The only download is the CSV export, which is caller-scoped and served with `Content-Disposition: attachment`.

## V13 API

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 13.1.3 | No sensitive data in API URLs | ✅ | See 8.3.1 |
| 13.2.1 | Only allowed HTTP methods | ✅ | BFF allow-list per method and path; the rest returns 404 |
| 13.2.2 | JSON schema validation | ✅ | Contracts plus strict models; contract coverage and enum-drift tests |

## V14 Configuration

| ID | Requirement | Status | Evidence |
|---|---|---|---|
| 14.2.1 | Components up to date | ✅ | Dependabot; scans in CI |
| 14.3.2 | Debug modes off in production | ✅ | `ENV=prod` disables the dev OTP inbox and dev routes; the production compose has no dev tools |
| 14.4.3 | Content-Security-Policy | ✅ | `script-src 'self'`, `frame-ancestors 'none'` (`vercel.json` hosted, nginx local) |
| 14.4.4 | `X-Content-Type-Options: nosniff` | ✅ | Vercel headers, nginx and BFF |
| 14.4.5 | HSTS | ✅ (hosted) | Vercel (`vercel.json`) and Caddy add `Strict-Transport-Security` |
| 14.4.6 | Referrer-Policy | ✅ | `no-referrer` |
| 14.5.x | HTTP request header validation | ✅ | Host-only cookie, SameSite=Strict, CSRF header check |
