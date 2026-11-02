# ADR 0005 — Keycloak with a backend-for-frontend (BFF)

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

The SPA must never hold OAuth tokens (CLAUDE.md rule 5). Staff and customers need MFA, password policy, brute-force protection and auditable login events. Services must authorise every call independently.

## Decision

- **Identity provider:** Keycloak realm `aurora` (realm export committed; secrets injected from the environment at import). TOTP is a default required action and seeded users get a pre-registered TOTP credential. Password policy: length 12, not the username, history 5. Brute-force protection: 5 failures, then increasing waits up to 15 minutes.
- **BFF** (FastAPI) is a confidential OIDC client using Authorization Code with **PKCE (S256)**, `state` and `nonce`. It validates the ID token (audience `aurora-bff`, nonce) and the access token (audience `pbip-services`, which Keycloak adds through an audience mapper). It checks that both tokens carry the same subject.
- **Sessions** live in Redis. The cookie `__Host-aurora_sid` (`HttpOnly; Secure; SameSite=Strict; Path=/`) holds only a 256-bit random id. Sessions expire after 15 minutes idle or 8 hours absolute, and a fresh id is issued on every login. Access tokens are refreshed server-side. Logout calls Keycloak's back-channel logout with the refresh token, which revokes it and ends the SSO session.
- **CSRF:** every mutation needs `X-CSRF-Token`, equal (constant-time compare) to a per-session random token returned by `/auth/me`. `SameSite=Strict` is a second layer of defence.
- **Proxy:** `/api/*` is an explicit allow-list (`bff/routes.py`). Each route lists allowed roles, upstream path and rate limits. Unlisted paths return 404, and wrong roles get 403 before any upstream call. Services validate the forwarded JWT (pinned RS256/ES256, issuer, audience, expiry) and check roles again.
- **Rate limits:** a Redis token bucket implemented as an atomic Lua script, keyed per user, with limits from SPEC 18.
- **Login events:** the BFF publishes `LoginSucceeded` and `DeviceSeen` (device id from a long-lived `__Host-aurora_did` cookie). Failed logins and password changes happen on Keycloak's pages, so a poller reads the Keycloak event store (service account with `view-events`) and publishes `LoginFailed` and `PasswordChanged`. The BFF has no database, so it `XADD`s directly instead of using an outbox. A lost login event only degrades a fraud feature for a short time and never moves money, so this exception to rule 7 is accepted.
- **IP handling:** only `/24` (IPv4) or `/48` (IPv6) prefixes appear in events (data minimisation).

## Consequences

- Tokens never reach JavaScript, so XSS cannot steal them. CSRF is mitigated twice.
- Session revocation is immediate: delete the Redis key.
- Redis becomes session-critical. It runs with AOF, and losing it forces users to log in again but loses no data.
- Live end-to-end tests drive Keycloak's HTML login forms (`tests/live/test_login_mfa.py`). Browser journeys come in Phase 8 with Playwright.
