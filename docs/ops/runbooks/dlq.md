# DeadLetterQueueNotEmpty

**Fires when** any consumer group moved a message to its dead-letter stream in the last hour. A message is dead-lettered after 5 failed attempts.

**Impact:** one event was not applied by one consumer, so the derived state it feeds is now incomplete. Depending on the consumer, that state could be a notification, an alert, analytics facts or features. The source of truth (ledger, transfers) is unaffected.

## Diagnose
1. The alert's `stream` and `group` labels name the consumer. List the dead letters with `XRANGE` on the DLQ stream (`docker compose exec redis redis-cli`). Each entry carries the original event and the last error.
2. Find the error in the consumer's logs, searching by the event id or `trace_id`.

## Act
1. Fix the cause (code bug → deploy a fix; bad data → correct it through the owning service).
2. Re-drive the message: re-add the original payload to the source stream with `XADD`. Consumers are idempotent (`processed_events`), so a duplicate is harmless.
3. Remove the handled entry from the DLQ (`XDEL`), and note it in the incident record.
