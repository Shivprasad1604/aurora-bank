#!/usr/bin/env bash
# Restore a PBIP backup (SPEC §24). Two modes:
#
#   infra/deploy/restore.sh --drill <dump>    restore into a scratch database `pbip_restore`, run
#                                             integrity checks, print timings, drop it. Production
#                                             is untouched. Use for the monthly drill.
#   infra/deploy/restore.sh --replace <dump>  real recovery: stop the app, restore over `pbip`,
#                                             start the app. Asks for confirmation.
#
# Integrity checks (both modes): every journal balances, no customer balance is negative, the
# audit trail is present; row counts are printed. See docs/ops/backup-restore.md.
set -euo pipefail

MODE="${1:-}"
DUMP="${2:-}"
CONTAINER="${PBIP_PG_CONTAINER:-pbip-postgres-1}"
PGUSER_="${POSTGRES_USER:-pbip_admin}"
COMPOSE="${PBIP_COMPOSE:-docker compose -f infra/compose/docker-compose.yml --env-file infra/compose/.env}"
APP_SERVICES="bff bff-events payments-core payments-worker risk-engine risk-worker intelligence intel-worker web"

if [[ "$MODE" != "--drill" && "$MODE" != "--replace" ]] || [[ ! -f "$DUMP" ]]; then
  echo "usage: $0 --drill|--replace <dump-file>" >&2
  exit 2
fi
if [[ -f "$DUMP.sha256" ]]; then
  (cd "$(dirname "$DUMP")" && sha256sum --check --status "$(basename "$DUMP").sha256") \
    || { echo "checksum mismatch: $DUMP" >&2; exit 1; }
fi

psql_() { docker exec -i "$CONTAINER" psql -U "$PGUSER_" -v ON_ERROR_STOP=1 -At "$@"; }
start=$(date +%s)

if [[ "$MODE" == "--drill" ]]; then
  TARGET=pbip_restore
  psql_ -d postgres -c "DROP DATABASE IF EXISTS $TARGET" -c "CREATE DATABASE $TARGET" > /dev/null
else
  TARGET="${POSTGRES_DB:-pbip}"
  read -r -p "Replace database '$TARGET' from $DUMP? Type the database name to confirm: " answer
  [[ "$answer" == "$TARGET" ]] || { echo "aborted"; exit 1; }
  # shellcheck disable=SC2086
  $COMPOSE stop $APP_SERVICES
  psql_ -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity
                        WHERE datname = '$TARGET' AND pid <> pg_backend_pid()" > /dev/null
  psql_ -d postgres -c "DROP DATABASE $TARGET" -c "CREATE DATABASE $TARGET" > /dev/null
fi

# Owners and grants are kept: roles are cluster-wide (created by infra/postgres/init at first
# boot), so the application role gets back exactly the privileges the migrations gave it.
# The extension (pgvector) is in the dump. Parallel restore needs a file, so copy it in.
docker cp "$DUMP" "$CONTAINER:/tmp/pbip-restore.dump"
docker exec "$CONTAINER" pg_restore -U "$PGUSER_" -d "$TARGET" --exit-on-error --jobs=4 \
  /tmp/pbip-restore.dump
docker exec "$CONTAINER" rm -f /tmp/pbip-restore.dump
restored=$(date +%s)

echo "== integrity checks on $TARGET"
unbalanced=$(psql_ -d "$TARGET" -c "
  SELECT count(*) FROM (
    SELECT journal_id FROM payments.journal_entries GROUP BY journal_id
    HAVING sum(CASE WHEN direction = 'DR' THEN amount_minor ELSE -amount_minor END) <> 0) j")
negative=$(psql_ -d "$TARGET" -c "
  SELECT count(*) FROM payments.balances WHERE available_minor < 0 AND NOT allow_negative")
audit=$(psql_ -d "$TARGET" -c "SELECT count(*) FROM audit.audit_events")
journals=$(psql_ -d "$TARGET" -c "SELECT count(*) FROM payments.journals")
transfers=$(psql_ -d "$TARGET" -c "SELECT count(*) FROM payments.transfers")
echo "journals=$journals transfers=$transfers audit_events=$audit"
echo "unbalanced_journals=$unbalanced negative_customer_balances=$negative"
if [[ "$unbalanced" != "0" || "$negative" != "0" || "$audit" -eq 0 ]]; then
  echo "INTEGRITY FAILED" >&2
  exit 1
fi

if [[ "$MODE" == "--drill" ]]; then
  psql_ -d postgres -c "DROP DATABASE $TARGET" > /dev/null
else
  # shellcheck disable=SC2086
  $COMPOSE up -d --wait $APP_SERVICES
fi
end=$(date +%s)
echo "restore ok: restore $((restored - start)) s, total $((end - start)) s (target ≤ 30 min)"
