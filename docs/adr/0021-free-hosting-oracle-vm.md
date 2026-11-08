# ADR 0021 — Back to Vercel + Oracle Always Free VM (zero budget)

- **Status:** Superseded by [ADR 0022](0022-pc-cloudflare-tunnel-vercel.md) as the chosen hosting (the owner prefers to run the backend on their own PC). Files kept as an unused option.
- **Date:** 2026-11-08
- **Supersedes:** [ADR 0020](0020-vercel-and-render.md) as the *chosen* hosting. Re-accepts [ADR 0019](0019-vercel-frontend-and-free-vm-backend.md).

## Context
ADR 0020 moved the backend to Render, which costs about $135 a month for this stack (the free tier has no workers or private services, 512 MB, spin-down, and a database that expires after 30 days). The owner then stated that they cannot spend any money.

## Decision
- Host the React app on **Vercel Hobby (free)** and the backend on **one Oracle Cloud Always Free Ampere VM** (scripted by `infra/deploy/`, Caddy for TLS, Docker Compose), as in ADR 0019. This is the only free option found that has enough memory for the stack.
- Keep `render.yaml`, `infra/render/` and their tests in the repository as a **paid alternative**; nothing deploys them unless the owner runs the Blueprint.
- Keep what ADR 0020 added that applies to both: the BFF `Origin` allow-list on state-changing requests, the `CLIENT_IP_HEADER` setting, the seeders' env-file overrides, and `vercel_config.py` accepting either `--domain` or `--api/--auth`.
- No CORS, as before: the browser only talks to the Vercel origin, which proxies `/api` and `/auth` to the VM.

## Consequences
- Cost is zero, but the owner needs an Oracle account (a card is requested for verification) and has to use SSH once to set the VM up. That trade was explicitly accepted.
- Oracle can reclaim idle Always Free instances and ARM capacity is sometimes unavailable in a region; there is no failover (threat model, residual risks).
- Nothing has been run on Oracle or Vercel yet.
