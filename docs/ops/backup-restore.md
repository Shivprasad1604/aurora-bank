# Backup and restore

**Targets (SPEC §20):** RPO ≤ 24 h and a restore drill ≤ 30 min. This page's scripts are the local drill; the hosted database uses Render's point-in-time recovery, which is a smaller RPO.

## Backup
- `infra/deploy/backup.sh` runs `pg_dump` inside the Postgres container: custom format, compressed, with owners and grants, so the application roles get their privileges back on restore.
- Every dump is verified with `pg_restore --list` and stored with a `.sha256` checksum.
- The newest 14 dumps are kept (`PBIP_BACKUP_KEEP`). If `PBIP_BACKUP_REMOTE` (an rclone remote) is set, each dump is also copied off the host.
- **Hosted (Render):** the database is backed up by Render, not by this script: point-in-time recovery for 3 days on the Hobby workspace plan or 7 days on Pro, plus 7-day logical backups ([Render docs](https://render.com/docs/postgresql-backups)). Restore from the database's **Recovery** page. The script and the drill below are for the local stack.
- Redis holds sessions, streams and caches. Its data is either rebuildable or covered by the outbox: unpublished events stay in Postgres until they are relayed. It uses AOF persistence and is not part of the backup. After a restore, users sign in again.

## Restore
| Mode | Command | Effect |
|---|---|---|
| Drill (monthly) | `infra/deploy/restore.sh --drill <dump>` | Restores into a scratch database `pbip_restore`, runs the integrity checks, prints timings, then drops it. Production is untouched. |
| Recovery | `infra/deploy/restore.sh --replace <dump>` | Asks you to type the database name, stops the app services, restores over `pbip`, runs the integrity checks, and starts the app. |

**Integrity checks:**
- every journal balances (Σ DR = Σ CR);
- no customer balance is negative (system accounts flagged `allow_negative` are excluded);
- the audit trail is present;
- the script prints row counts.

**After a real recovery:**
1. Run `docker compose exec payments-worker python -m payments_core.workers reconcile` (expect 0 breaks).
2. Verify the audit chain (Ops → Audit log → Verify chain).
3. Record the incident ([incident-template.md](incident-template.md)).

## Drill log

| Date (IST) | Where | Dump | Backup | Restore | Total | Checks |
|---|---|---|---|---|---|---|
| 2026-11-08 | Dev laptop (Docker Desktop), full seeded dataset | 88 MB (220,083 journals, 32,172 transfers, 3,153 audit events) | 23 s | 25 s | **29 s** | 0 unbalanced journals, 0 negative customer balances ✅ |

Repeat the local drill monthly and add each run to this table. For the hosted database, run Render's recovery into a new database once after the first deployment and record the time here.
