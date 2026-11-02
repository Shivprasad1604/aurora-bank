# ADR 0002 — Transactional outbox with Redis Streams

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

State changes (transfer status, ledger postings, payee adds, alerts) must reach other services: the risk engine's feature store, intelligence analytics and the audit writer. If a service writes to the DB and then publishes to a broker, there are two failure modes: the event is lost if the process dies between the two steps, or a phantom event is published when the DB transaction rolls back. Kafka would be the usual choice at bank scale, but it is heavy for a single VM and a 16 GB laptop.

## Decision

- **Transactional outbox:** producers insert the event envelope into their schema's `outbox` table **in the same DB transaction** as the state change.
- **Relay:** a worker selects `published_at IS NULL ORDER BY created_at LIMIT 500 FOR UPDATE SKIP LOCKED`, runs `XADD` to Redis Streams (`MAXLEN ~ 1,000,000`), then marks the rows published. Several replicas can run concurrently. The relay stops at the first failed row, so order within a batch is preserved.
- **Consumers:** consumer groups (`XREADGROUP`). Handlers record `(event_id, consumer)` in `processed_events` inside their own transaction, which makes at-least-once delivery effectively once. A message is `XACK`ed only after success. Failures stay pending and are retried through `XAUTOCLAIM` after a back-off. After 5 failures the message moves to `<stream>.dlq` (metric `dlq_messages_total`, alert when non-empty).
- **Envelope:** `{event_id (uuid7), event_type, schema_version, occurred_at, producer, trace_id, subject, payload}`, with JSON Schemas in `contracts/events/`.
- Redis runs with AOF (`appendonly yes`) and `noeviction`, so stream data survives restarts and is never evicted.

## Consequences

- An event is published if and only if its transaction commits.
- Consumers must be idempotent. This is enforced by the `processed_events` pattern and covered by tests.
- Redis Streams has weaker durability than Kafka (AOF fsync every second). This is acceptable because the outbox in Postgres is the system of record, and lost stream entries can be re-published by resetting `published_at`.
- Ordering is per stream, not global. Consumers must not assume cross-stream ordering.
