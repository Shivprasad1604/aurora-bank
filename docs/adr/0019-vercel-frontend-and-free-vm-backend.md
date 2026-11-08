# ADR 0019 — React app on Vercel, backend on an Oracle Always Free VM

- **Status:** Accepted (re-accepted by [ADR 0021](0021-free-hosting-oracle-vm.md): the owner has no budget, and this is the only free option that can run the stack).
- **Date:** 2026-11-08
- **Supersedes:** the hosting parts of the Phase 9 plan (a VM serving everything, signed GHCR images). Local development is unchanged.

## Context
The owner chose Vercel and Render, with a hard requirement that everything is **free**. The backend is about nine always-on services (three APIs, a BFF, three workers, Keycloak), plus Postgres with pgvector and Redis with Streams, and it uses roughly 3–4 GB of memory.

Render's free tier cannot host that:
- A free web service has 512 MB of RAM and 0.1 CPU; Keycloak alone needs more than that.
- All free services share about 750 instance hours a month, which covers roughly one always-on service.
- Free services sleep after 15 minutes of inactivity, and a sleeping worker means the outbox stops draining and payments stop completing.
- Background workers and private services have no free tier at all.
- Free Postgres expires after 30 days and has no backups; free Key Value can lose its data.

Fitting the system into free tiers would mean replacing Keycloak and merging the services, which breaks the architecture rules (CLAUDE.md rule 8) and the tests built on them.

## Decision
- **Frontend: Vercel (free).** It serves the static build of `apps/web`. `vercel.json` rewrites `/api/*` and `/auth/*` to the backend, so the browser sees **one origin** and the `__Host-aurora_sid` cookie, CSRF and the CSP work unchanged (CLAUDE.md rule 5). The security headers that nginx set move into `vercel.json`.
- **Backend: one Oracle Cloud Always Free Ampere A1 VM (arm64)**, running the existing Docker Compose stack with a production overlay.
  - **Caddy** terminates TLS for `api.`, `auth.`, `mail.` and `grafana.` subdomains of one base domain. With only an IP address, the free `sslip.io` service resolves any subdomain to it.
  - Only Caddy listens publicly. Postgres, Redis, Keycloak and MLflow bind to the VM's loopback, so seeding and SSH tunnels work.
- **Images are built on the VM** from the checked-out source. The free VM is arm64, so amd64 images from CI would not run, and a registry and signing step would add cost and complexity for a single host.
- **No nginx container in production.** Local development still uses it.
- **Client IP:** the BFF reads the address from `x-vercel-forwarded-for`, which Vercel overwrites, rather than the first `X-Forwarded-For` entry. Caddy replaces `X-Forwarded-For` with Vercel's address, so without this setting every user would share one login rate-limit bucket. A new BFF setting, `CLIENT_IP_HEADER`, selects the header; if it is missing the socket peer is used, never a forgeable header.
- **Mailpit** receives OTP and alert emails and is shown at `mail.<domain>` behind basic auth; there is no real email in this deployment. The dev OTP inbox stays off (`ENV=prod`, and the Vercel build forces `VITE_ENV=prod`).
- **Backups** stay `backup.sh` on a systemd timer (a free managed database would not support pgvector and Streams reliably; unconfirmed).

## Consequences
- **Free:** Vercel hobby and Oracle Always Free cost nothing, but both can change their terms. Reports say Oracle cut the free Ampere allowance in 2026 (to about 2 OCPU and 12 GB; unconfirmed) and reclaims idle instances. The stack fits in 12 GB, and the platform's idle rule is a risk to watch (see the deployment guide).
- **Not high availability:** one VM, one region, RPO 24 h. This is a demo.
- **The VM is the only trusted perimeter.** Anyone who learns the `api.` host can call it without going through Vercel. The BFF still enforces sessions, CSRF, roles and Keycloak's brute-force lockout, but the per-IP login limit can be bypassed by a direct caller who forges `x-vercel-forwarded-for` (residual risk 8 in the threat model).
- **Proxy limits:** Vercel's proxy allows a response up to 120 seconds before the first byte, and a stream may continue as long as data arrives at least that often ([Vercel changelog](https://vercel.com/changelog/cdn-origin-timeout-increased-to-two-minutes)). Both streams (transfer status and assistant answers) already send keepalive pings every 10–15 seconds, so they fit. Vercel's documentation does not mention server-sent events explicitly, so this has to be confirmed on a real deployment (checklist in the deployment guide).
- **First-hop latency:** every API call goes browser → Vercel → VM. The VM region should be chosen near the Vercel function region.
- The cookie, OIDC redirect URIs and CSP now depend on the Vercel URL, so changing it means regenerating `vercel.json`, the `.env` and the Keycloak realm import.
