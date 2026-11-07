# TransferErrorRateHigh

**Fires when** more than 0.5% of `/v1/transfers*` requests to payments_core return 5xx, sustained for 10 minutes.

**Impact:** customers cannot create, confirm or view transfers. Money is safe: a failed request rolls back its database transaction, and retries are idempotent (`Idempotency-Key`).

## Diagnose
1. Grafana → **Payments** and **Platform overview**: is this one route or all of them? Is it one service or all?
2. Logs: `docker compose logs payments-core --since 15m | grep '"level": "error"'`. The `event` and `error_code` fields name the failure, and the `trace_id` links it to the BFF log.
3. Dependencies:
   - Postgres: `docker compose ps postgres`; look for a connection-limit message in the logs.
   - Redis.
   - The risk engine: if it is down, transfers still succeed under the fail-safe policy, so a risk outage alone should not raise 5xx.

## Act
- **Database:** connection exhaustion → restart the noisiest client service, then check `max_connections` (300).
- **Bad deploy:** roll back to the previous tag (`deploy.yml` → manual run with the previous `v*`).
- **Never** edit balances or journals by hand. Ledger corrections go only through `LedgerService.post` (a reversal journal).

## Close
- The error rate stays below 0.5% for 30 minutes.
- Reconciliation reports 0 breaks (see [reconciliation-break.md](reconciliation-break.md)).
