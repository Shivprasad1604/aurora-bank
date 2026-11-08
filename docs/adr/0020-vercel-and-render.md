# ADR 0020 — React app on Vercel, backend on Render

- **Status:** Superseded by [ADR 0021](0021-free-hosting-oracle-vm.md) as the chosen hosting (cost: the owner has no budget). The Render blueprint stays as a paid alternative.
- **Date:** 2026-11-08
- **Supersedes:** [ADR 0019](0019-vercel-frontend-and-free-vm-backend.md) (Oracle Always Free VM). The owner finalised Vercel + Render and asked to remove the Oracle VM, SSH and manual nginx requirements.

## Context
The system is about nine always-on processes (a BFF, three APIs, four workers, Keycloak, a mail sink), a PostgreSQL database with `pgvector`, and a Redis-compatible store with Streams. Earlier instructions asked for the hosting to be **free**; the final choice is Vercel plus Render.

What Render's documentation says (fetched 2026-11-08):
- **Free tier:** web services only, 512 MB, about one always-on service of hours per workspace, spin-down after 15 minutes, no private services or background workers, free Postgres expires after 30 days with no backups, free Key Value loses data. The stack cannot run on it.
- **Paid:** background workers, private services, pre-deploy commands, Postgres with `pgvector` (versions 13–18) and point-in-time recovery, and Key Value (Valkey 8) with `noeviction` and persistence.
- **Not stated:** Redis Streams on Key Value, how Render sets forwarded-address headers, the HTTP response timeout, SSE.

## Decision
- **Frontend: Vercel (Hobby, free).** `vercel.json` rewrites `/api/*` and `/auth/*` to the BFF on Render and carries the security headers. The browser keeps one origin, so the `__Host-` / `SameSite=Strict` session cookie, the CSRF token and the CSP work as designed (CLAUDE.md rule 5).
- **Backend: Render, defined by `render.yaml`, paid plans, region Singapore** (nearest to the owner).
  - Public web services: the BFF, Keycloak, and Mailpit (demo OTP mailbox behind basic auth).
  - Private services: payments-core, risk-engine, intelligence. They can only be reached by other Render services.
  - Four background workers, one Postgres database, one Key Value store.
  - **Monthly cost: $135** from Render's price list (about $135 plus database storage). This is a paid deployment: **nothing is created until the owner runs the Blueprint**.
- **Database: PostgreSQL on Render, not MongoDB Atlas.** The ledger depends on PostgreSQL transactions, row locks, insert-only grants (`REVOKE UPDATE, DELETE`) and `pgvector`; none of that maps to MongoDB, and rewriting the ledger would break CLAUDE.md rules 2 and 8. One database serves all services through separate schemas and roles, as before; Keycloak gets its own role and schema in the same database.
- **No CORS.** The browser calls only the Vercel origin. No `Access-Control-*` headers are added anywhere, `connect-src 'self'` blocks other hosts, and the BFF refuses state-changing requests whose `Origin` is not the app's origin (plus an explicit allow-list, `EXTRA_ALLOWED_ORIGINS`, for preview URLs). Calling the Render URL directly from the browser would break the cookie (`__Host-` needs the same host; `SameSite=Strict` needs the same site) and is not supported.
- **Glue instead of Render-specific code.** `infra/render/entrypoint.py` builds `DATABASE_URL` and the other URLs at container start (percent-encoding generated passwords) and expands `*_TEMPLATE` variables; `infra/render/bootstrap_db.py` creates roles, schemas and extensions idempotently as each backend's pre-deploy command. The services themselves are unchanged.
- **Client IP:** `CLIENT_IP_HEADER=x-vercel-forwarded-for` (Vercel overwrites it). Render's forwarded-address behaviour is undocumented in what was read, so it is not relied on.
- **Seeding without SSH:** `make seed-hosted` runs from the owner's machine against Render's external addresses, which the owner opens for their IP temporarily.
- **Fraud model:** the hosted demo runs on **rules only**. The model and MLflow registry have no place on Render: no shared storage between the engine and its worker, and no MLflow service in the blueprint.
- **Removed:** the Oracle VM, `setup-vm.sh`, `deploy.sh`, `make-env.sh`, Caddy, the production compose overlay and the SSH deploy workflow. Local development is unchanged (Docker Compose and nginx).

## Consequences
- The hosted stack costs money continuously; free is not possible with this architecture on these platforms.
- Several behaviours are **assumed from documentation and unverified until the first deploy** (listed in the deployment guide, "Known limits"): the database owner's `CREATE ROLE`/`CREATE EXTENSION` rights, Streams on Key Value, `fromService` self-references, quoting in `preDeployCommand`, SSE through Vercel's proxy, and the proxy's forwarded headers.
- The BFF's URL is public. Anyone who learns it can bypass Vercel and forge the client-IP header to evade the per-IP login limit; sessions, CSRF, the Origin check, roles and Keycloak's brute-force lockout still protect accounts.
- A third party (Vercel) terminates the browser's TLS and sees all proxied traffic. The data here is synthetic.
- Observability is Render's dashboards; the Prometheus/Grafana stack stays for local use.
- Postgres has 100 connections on the chosen plan, so pools are small (`DB_POOL_SIZE=5`, one gunicorn worker per service); a test keeps the budget honest.
