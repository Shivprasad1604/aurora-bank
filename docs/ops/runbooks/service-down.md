# ServiceDown

**Fires when** Prometheus cannot scrape a service or worker for 2 minutes.

**Impact by component:**

| Down | Effect |
|---|---|
| payments-core | No accounts, payees or transfers. Customer-facing outage (P1). |
| risk-engine | Payments continue under the fail-safe policy. See [risk-failsafe.md](risk-failsafe.md). |
| intelligence | Insights, recommendations and the assistant are unavailable. The rest works. |
| bff | Whole web app down (P1). |
| a worker | Events queue in the outbox. See [outbox-lag.md](outbox-lag.md). |

## Act
1. Check `docker compose ps` and `docker compose logs <service> --tail 200`.
2. Restart it: `docker compose up -d <service>`. All services have `restart: unless-stopped`, so a crash loop shows as a rising restart count in `docker inspect`.
3. **Health check failing:** `/health/ready` reports which dependency is down (database, Redis, model).
4. **Database disk or Key Value memory full (Render):** `aurora-db` storage can be increased in the dashboard (it can grow, not shrink); a full `aurora-kv` (`noeviction`) makes writes fail, so raise its plan. Never delete the database to free space.
