# Runbooks

One runbook per alert in `infra/observability/alert-rules.yml`. Each alert's `runbook_url` annotation points to its runbook.

| Alert | Severity | Runbook |
|---|---|---|
| TransferErrorRateHigh | page | [transfer-errors.md](transfer-errors.md) |
| TransferConfirmSlow | page | [transfer-confirm-latency.md](transfer-confirm-latency.md) |
| RiskFailsafeHigh | page | [risk-failsafe.md](risk-failsafe.md) |
| OutboxLagHigh | page | [outbox-lag.md](outbox-lag.md) |
| DeadLetterQueueNotEmpty | ticket | [dlq.md](dlq.md) |
| ReconciliationBreak | page | [reconciliation-break.md](reconciliation-break.md) |
| FeatureDrift | ticket | [model-drift.md](model-drift.md) |
| AssistantErrorRateHigh | ticket | [assistant-errors.md](assistant-errors.md) |
| ServiceDown | page | [service-down.md](service-down.md) |

**Severity:** `page` means act now (money or customers are affected). `ticket` means handle during working hours.

**Where to look:**
- Grafana: http://localhost:3000 (folder "Aurora").
- Prometheus: http://localhost:9090.
- Alertmanager: http://localhost:9093. Locally, alerts are emailed to Mailpit at http://localhost:8025.
- Logs: `make logs`, or `docker compose logs <service>`. Logs are JSON; filter by `trace_id`.

**`docker compose` in these runbooks** means the project's local stack (`docker compose -f infra/compose/docker-compose.yml --env-file infra/compose/.env`). On Render there is no shell: use the service's **Logs**, **Metrics** and **Events** pages instead, and **Manual Deploy → Restart** to restart a service. Container names locally are `pbip-<service>-1`.

| Runbook says (local) | On Render |
|---|---|
| `docker compose logs <service>` | the service's **Logs** page (filter by the `trace_id` from an error message) |
| `docker compose ps`, `docker stats` | **Events** and **Metrics** pages; the health check shows as the service status |
| `docker compose up -d <service>` / restart | **Manual Deploy → Restart** (or redeploy) on that service |
| `--scale <service>=2` | raise the instance count or plan in the dashboard (Postgres connections are the limit: 100) |
| `docker compose exec redis redis-cli …` | `redis-cli -u <external URL>` from your machine, after allowing your IP on `aurora-kv` |
| `docker compose exec postgres psql …` | `psql <external connection string>`, after allowing your IP on `aurora-db` |
| `docker compose exec <service> python -m …` (`reconcile`, `drift`) | no shell is available in the dashboard. Reconciliation also runs every 6 hours inside `aurora-payments-worker`; running either command on demand on Render (a one-off Job) has not been verified |
| Grafana, Prometheus, Alertmanager | not deployed on Render; the alert rules still say what to watch in Render's Metrics |

Record every page using [../incident-template.md](../incident-template.md).
