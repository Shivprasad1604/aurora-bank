# ADR 0022 — Demo hosting: your PC + Cloudflare quick tunnel + Vercel

- **Status:** Accepted. Replaces [ADR 0021](0021-free-hosting-oracle-vm.md) as the chosen hosting; the Oracle VM files stay in the repository as an unused option, as does `render.yaml` ([ADR 0020](0020-vercel-and-render.md)).
- **Date:** 2026-11-08

## Context
The owner can spend nothing and the app is a college demo, so it does not need to be up around the clock. They chose to run the whole backend in Docker Desktop on a Windows PC, reach it through a Cloudflare tunnel, and keep the React app on Vercel.

What Cloudflare's documentation says (read 2026-11-08): a *quick tunnel* needs no account or domain, but it has no uptime guarantee, caps at 200 in-flight requests, **does not support Server-Sent Events**, and gets a **new hostname every time it starts**. A *named* tunnel has a stable hostname but needs a domain added to Cloudflare, which is not free. Vercel Hobby proxies external rewrites for at most 120 s per request and is for non-commercial use; whether streaming passes through its proxy is not documented.

## Decision
- **Quick tunnel**, accepting the changing address. `tools/tunnel_demo.py start` brings the stack up, starts `cloudflared`, writes `vercel.json` for the new address and redeploys the app with the Vercel CLI. The presenter runs it before each demo.
- **One tunnel, one public address.** A small Caddy container (`infra/tunnel/Caddyfile`, plain HTTP on `127.0.0.1:8088`) routes `/kc/*` to Keycloak and everything else to the BFF. Vercel proxies `/api`, `/auth` and `/kc` to it, so the browser only ever sees the Vercel address.
- **Keycloak under `/kc` on the Vercel origin** (`--http-relative-path=/kc`, `--hostname=<app>/kc`). The OIDC issuer therefore stays `https://<app>/kc/realms/aurora` although the tunnel address changes, so tokens, the imported realm and the services' configuration do not depend on the tunnel. The admin console and master realm are blocked at the proxy. Keycloak's pages are excluded from Vercel's CSP header (they carry their own).
- **Compose:** `docker-compose.tunnel.yml` overlay, project name `pbipdemo` (separate volumes from the dev stack), loopback-only published ports, lower memory limits for an 8 GB machine, ENV=prod (no dev OTP inbox). The base compose file now builds Keycloak's internal URLs from `KC_PATH` (empty by default, so local development is unchanged).
- **Live updates:** the transfer page keeps its `EventSource` and now also polls the transfer every 3 s, so it is correct if the tunnel buffers the stream. The assistant's streamed answer arrives as one piece if the stream is buffered; it still works.
- **Secrets:** `tools/tunnel_demo.py env` generates fresh random secrets into the git-ignored `infra/compose/.env.tunnel`.
- **Mail:** OTP emails land in Mailpit at `http://localhost:8025` on the PC; it is not exposed publicly.

## Consequences
- Zero cost; no domain, no cloud account except Vercel (free Hobby). The demo is up only while the PC, Docker, the tunnel window and the internet are.
- Each start changes the tunnel address and needs a Vercel redeploy (about a minute). Sessions are kept in Redis (which keeps its volume) and the cookie belongs to the Vercel host, so they should survive a restart, but this is untested; signing in again always works.
- Quick tunnels may be rate-limited or dropped by Cloudflare at any time; the demo should be rehearsed and the local fallback (`http://localhost:8000` with `make up`) kept ready.
- Unverified until first run: streaming and the 120 s proxy limit through Vercel, Keycloak sign-in through the Vercel proxy end to end, Vercel's handling of `/kc` redirects and cookies.
