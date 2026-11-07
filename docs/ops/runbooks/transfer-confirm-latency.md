# TransferConfirmSlow

**Fires when** the p95 of `POST /v1/transfers/{transfer_id}/confirm` exceeds 800 ms for 10 minutes. The SPEC §20 target is p95 < 800 ms at 30 transfers/s.

**Impact:** slow payments. Customers may retry; idempotency keys keep retries safe.

## Diagnose
1. Grafana → **Risk engine** → "Scoring latency p99". Confirm waits on risk scoring (150 ms timeout), so slow scoring shows up here first.
2. **Payments** → "Ledger journals posted": a drop alongside slow confirms points to database lock contention. Balance rows are locked in ascending id order, so this means contention, not deadlock.
3. Postgres activity: in `docker compose exec postgres psql -U <admin> -d pbip`, query `pg_stat_activity` for non-idle sessions ordered by `now() - query_start`.
4. Host CPU. On a saturated host (seen on the dev laptop) everything queues. Check `docker stats`.

## Act
- **Scale out:** `docker compose up -d --scale payments-core=2` (stateless; see the scaling result in `docs/testing/performance-report.md`).
- **Risk engine slow:** see [risk-failsafe.md](risk-failsafe.md). Confirms continue under the fail-safe policy if the engine times out.
