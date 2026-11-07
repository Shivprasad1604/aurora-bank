# OutboxLagHigh

**Fires when** the oldest unpublished row in a service's transactional outbox is more than 30 s old for 2 minutes.

**Impact:**
- Events are delayed, not lost: rows stay in the outbox until they are published.
- The delays show up as late notifications, late fraud alerts (cases), late analytics, and transfer status streams that lag.

## Diagnose
1. Grafana → **Event pipeline**: "Outbox pending rows" and "Published per second" for the service in the alert's `service` label.
2. Is the relay running? `docker compose ps payments-worker risk-worker intel-worker`, and their logs.
3. Is Redis healthy? `docker compose exec redis redis-cli ping`, and its memory: `redis-cli info memory`. Redis runs with `noeviction`, so a full Redis rejects writes.

## Act
- **Worker down:** `docker compose up -d <worker>`. The relay drains in order, and the consumers are idempotent (`processed_events`), so replays are safe.
- **Redis down or restarted:** once Redis is back the relay resumes by itself, which is verified by the resilience suite (`tests/resilience/`).
- Do not delete outbox rows.
