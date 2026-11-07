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

Record every page using [../incident-template.md](../incident-template.md).
