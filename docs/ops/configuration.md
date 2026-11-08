# Configuration reference

All configuration is environment variables, and there are no config files with secrets. Variables come from three places:

- `infra/compose/.env`, the stack env file. It is git-ignored, and [`infra/compose/.env.example`](../../infra/compose/.env.example) documents every variable.
- Docker Compose, which wires them into each container as the settings below.
- The pydantic `Settings` classes (`services/*/src/*/settings.py`), which validate them at start-up. A missing or invalid secret stops the service.

Secrets marked 🔒 must be fresh random values on the VM. The dev defaults in `.env.example` are public.

## Stack env file

| Variable | Used by | Purpose |
|---|---|---|
| `ENV` | all services | `dev` enables the dev OTP inbox and dev routes; `prod` disables them |
| `COMPOSE_PROJECT_NAME` | compose | Container name prefix (`pbip`) |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` 🔒 / `POSTGRES_DB` | postgres, scripts | Admin role (migrations bootstrap, backups) |
| `POSTGRES_HOST_PORT` | compose (dev) | Host port for Postgres; use 5433 if 5432 is busy. Not published on the VM. |
| `PBIP_APP_PASSWORD` 🔒 | services | Application role (DML only; journals, entries and audit insert-only) |
| `PBIP_MIGRATOR_PASSWORD` 🔒 | `*-migrate` | Migration role (DDL) |
| `KEYCLOAK_DB_PASSWORD` 🔒 | keycloak | Keycloak's own database |
| `REDIS_URL` | services | Streams, sessions, rate limits, caches |
| `KEYCLOAK_ADMIN` / `KEYCLOAK_ADMIN_PASSWORD` 🔒 | keycloak | Admin console (never public on the VM) |
| `AURORA_BFF_CLIENT_SECRET` 🔒 | bff, keycloak | OIDC confidential client for the BFF |
| `PBIP_WORKERS_CLIENT_SECRET` 🔒 | services, tools | Client-credentials client for service-to-service calls |
| `OIDC_PUBLIC_ISSUER` | bff, services | Issuer as the browser sees it (`https://auth.<domain>/realms/aurora` on the VM) |
| `PBIP_MASTER_KEY_B64` 🔒 | payments_core | 32-byte key that wraps per-record data keys (AES-256-GCM) for PII at rest. Rotating it requires re-wrapping the stored keys. |
| `PBIP_HMAC_KEY` 🔒 | payments_core | Keyed hashes for account-number lookups |
| `OTP_PEPPER` 🔒 | payments_core | Pepper for stored OTP hashes |
| `NETWORK_CALLBACK_SECRET` 🔒 | payments_core | HMAC key for payment-network callbacks |
| `SESSION_SECRET` 🔒 | bff | Session and CSRF token secret |
| `LLM_PROVIDER` | intelligence | `fake` (templates over tool data), `anthropic`, or `openai_compatible` (incl. Ollama) |
| `LLM_MODEL` / `LLM_API_KEY` 🔒 / `LLM_BASE_URL` | intelligence | Assistant model settings. Use a provider with a no-retention agreement. |
| `GRAFANA_ADMIN_USER` / `GRAFANA_ADMIN_PASSWORD` 🔒 | grafana | Grafana login |
| `VITE_ENV` | web build | `dev` shows the dev OTP inbox in the UI; the Vercel build (`vercel.json`) forces `prod` |
| `PBIP_DOMAIN` | VM | Base host of the VM; `api.`, `auth.`, `mail.`, `grafana.` subdomains (use `<ip-with-dashes>.sslip.io` for a bare IP) |
| `PBIP_APP_URL` | VM | The Vercel URL. Becomes the BFF's `PUBLIC_BASE_URL` (OIDC redirect, cookie origin) and Keycloak's redirect and logout URIs |
| `OIDC_PUBLIC_HOSTNAME` | VM | Keycloak as seen by the browser (`https://auth.<PBIP_DOMAIN>`) |
| `ACME_EMAIL` | VM | Let's Encrypt notices (Caddy) |
| `MAIL_BASIC_AUTH_HASH` | VM | bcrypt hash protecting the demo mailbox |
| `PBIP_BACKUP_DIR` / `PBIP_BACKUP_KEEP` / `PBIP_BACKUP_REMOTE` | backup.sh | Backup location, retention (14) and optional rclone remote |

## Service settings and their defaults

These are set by compose from the variables above, or left at their defaults.

| Setting | Service | Default | Notes |
|---|---|---|---|
| `session_idle_seconds` / `session_absolute_seconds` | bff | 900 / 28,800 | 15 min idle, 8 h absolute |
| `cookie_secure` | bff | true | `__Host-` cookies need Secure (browsers allow it on localhost) |
| `upstream_timeout_s` | bff | 15 s | Per-call timeout to the services (long enough for assistant turns) |
| `client_ip_header` (`CLIENT_IP_HEADER`) | bff | empty (first `X-Forwarded-For`); `x-vercel-forwarded-for` hosted | Header the outermost proxy overwrites with the real client IP, used for the per-IP login limit. Missing header → socket peer |
| `risk_timeout_ms` | payments_core | 150 | Above this the fail-safe policy decides (SPEC 13.5) |
| `risk_client` | payments_core | `http` | `http` uses the real engine with breaker and fail-safe; `fake` is for tests and dev without an engine. Never use `fake` on the VM. |
| `hold_ttl_days`, `idempotency_ttl_hours` | payments_core | 7 days / 24 h | Expiry of funds holds and idempotency records |
| `ruleset_cache_seconds` | risk_engine | 10 s | How long a process caches the active ruleset |
| `model_dir`, `mlflow_tracking_uri` | risk_engine | `ml/fraud/artifacts`, `http://localhost:5000` | Champion and challenger artefacts (`mlflow:5000` inside compose) |
| `reco_ttl_days`, `kb_dir`, `kb_embedder` | intelligence | 7, `data/kb`, `minilm` | Recommendation freshness; knowledge base; embedder (`hashing` is for tests only) |
| `llm_effort` | intelligence | `low` | Reasoning effort for the hosted model |
| `db_pool_size` / `db_max_overflow` | all | 20 / 20 | SQLAlchemy pool per process (× gunicorn workers; Postgres allows 300 connections) |

Process-level variables, not in the env file:

| Variable | Default | Purpose |
|---|---|---|
| `WORKER_METRICS_PORT` | 9100 | `/metrics` port of background workers (`0` disables it) |
| `PROMETHEUS_MULTIPROC_DIR` | fresh temp dir per gunicorn master | Shared metric files so `/metrics` aggregates every worker (`pbip_common/gunicorn_conf.py`) |
