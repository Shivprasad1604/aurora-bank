#!/usr/bin/env bash
# Nightly logical backup of the PBIP database (SPEC §24; RPO ≤ 24 h).
#
#   infra/deploy/backup.sh [backup-dir]        default dir: /var/backups/pbip (or $PBIP_BACKUP_DIR)
#
# Writes pbip-<UTC timestamp>.dump (pg_dump custom format, compressed) plus a .sha256 file, keeps
# the newest $PBIP_BACKUP_KEEP (default 14) dumps, and — when $PBIP_BACKUP_REMOTE is set (an
# rclone remote such as "s3:aurora-backups/pbip") — copies the dump off the host.
# Local backup drills only (the hosted database is backed up by Render). Exit code ≠ 0 on failure.
set -euo pipefail

DIR="${1:-${PBIP_BACKUP_DIR:-/var/backups/pbip}}"
KEEP="${PBIP_BACKUP_KEEP:-14}"
CONTAINER="${PBIP_PG_CONTAINER:-pbip-postgres-1}"
DB="${POSTGRES_DB:-pbip}"
PGUSER_="${POSTGRES_USER:-pbip_admin}"

mkdir -p "$DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="$DIR/pbip-$stamp.dump"
tmp="$out.partial"

# pg_dump inside the container: no client install on the host, version always matches the server.
# Owners and grants are kept so a restore gives the application role its privileges back.
docker exec "$CONTAINER" pg_dump -U "$PGUSER_" -d "$DB" --format=custom --compress=6 > "$tmp"
# A dump that pg_restore cannot list is not a backup.
docker exec -i "$CONTAINER" pg_restore --list > /dev/null < "$tmp"
mv "$tmp" "$out"
(cd "$DIR" && sha256sum "$(basename "$out")" > "$(basename "$out").sha256")

# Retention: newest $KEEP dumps.
ls -1t "$DIR"/pbip-*.dump 2>/dev/null | tail -n +"$((KEEP + 1))" | while read -r old; do
  rm -f "$old" "$old.sha256"
done

if [[ -n "${PBIP_BACKUP_REMOTE:-}" ]]; then
  rclone copy "$out" "$PBIP_BACKUP_REMOTE/" && rclone copy "$out.sha256" "$PBIP_BACKUP_REMOTE/"
fi

echo "backup ok: $out ($(du -h "$out" | cut -f1))"
