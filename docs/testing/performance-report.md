# Performance report (SPEC §20)

**Where these numbers come from:** the k6 suites in `tests/load/` (`make load`), run inside the compose network against the full stack on the **development laptop**.

- **Laptop:** Windows 11, an Intel i5-1235U (15 W, 2 P + 8 E cores) and Docker Desktop with a 7.6 GB VM. Its CPU sits at 70–98% busy with the stack idle (see `docs/PROGRESS.md`, "Blocked / deferred").
- **SPEC targets:** they assume the deployment VM (4 dedicated vCPU, 16 GB). Re-run `make load` there; this page records the laptop numbers honestly, including misses.
- **Sessions:** k6 cannot drive the Keycloak MFA form, so `tests/load/prepare.py` signs in seeded customers with password + TOTP, paced to the BFF login limit of 20/min per IP.

## Results (2026-11-08)

| Target (SPEC §20) | Suite | Load | Result | Status |
|---|---|---|---|---|
| Read APIs p95 < 300 ms | `read_apis.js` | 40 req/s for 60 s, 6 endpoints | **p95 47 ms**, max 176 ms, 0 errors (run 1) | ✅ |
| Recommendations p95 < 300 ms | `read_apis.js` (tag `api:recommendations`) | in the mix above | **p95 23–29 ms** | ✅ |
| Collect 200 events/s, p95 < 100 ms | `collect.js` | 20 batches/s × 10 events for 60 s | **p95 33 ms**, 0 errors (run 1); p95 45 ms (run 2) | ✅ |
| Risk scoring p99 < 150 ms at 50 req/s | `risk.js` | 50 req/s for 60 s, service token | 50 req/s achieved with 0 errors. p95 141 ms (run 1); p95 196 ms and **p99 581 ms** (run 2) | ❌ on laptop (see analysis) |
| Transfer confirm p95 < 800 ms at 30 transfers/s | `transfers.js` | target 30 transfers/s; 100 sessions | Idle: create 40–120 ms, confirm 80–120 ms. Under load: **5.7 transfers/s**, confirm p95 10.9 s, 0.25% errors | ❌ on laptop (see analysis) |
| 200 concurrent sessions, errors < 0.5% | `concurrency.js` | 100 sessions (200 crashed Docker Desktop's VM twice) | **0 errors in 7,529 requests**, 60 req/s, p95 1.6 s (after the refresh fix) | ✅ at 100 / ⚠️ 200 not measurable here |
| Scaling ≥ 1.6× with 2 replicas | `risk.js MODE=max` | — | Not measured: Docker Desktop was unstable under load | ⏳ VM |

Raw k6 summaries are written to `tests/load/results/` (git-ignored).

## Analysis

**Transfers:**
- The latency is queueing in the application tier, not slow work. A single transfer takes 40–120 ms (create) and 80–120 ms (confirm) on an idle stack.
- Under load, Postgres is mostly idle, waiting on its clients (`ClientRead` in `pg_stat_activity`, about 6% CPU). Meanwhile `payments-core` (2 gunicorn workers) and the BFF take the CPU on an already saturated host.
- Each transfer is 4–5 requests through nginx, the BFF and payments-core (including a risk-engine call). At about 25 payments-core requests/s, the two workers are saturated.
- On the VM: raise `-w` to 4, and/or run `docker compose up --scale payments-core=2` (stateless, SPEC scaling target), then re-measure.

**Risk scoring:** this target passed at 86–125 ms p99 in Phases 3–5, with no change to the risk path since. Server-side timings on an idle stack are about 3 ms for features and about 2 ms for the model. The p99 tail is host CPU queueing (see "Blocked / deferred"). Re-measure on the VM.

**Concurrency:**
- Run 2 failed with 401s, which exposed a **real bug**. Keycloak rotates refresh tokens and rejects reuse. When a page's parallel requests found the access token near expiry, they all refreshed: one succeeded, and the rest failed and **deleted the session**, logging the user out.
- The fix is a single-flight refresh behind a Redis lock (`bff/app.py::refresh_tokens`), with a regression test (`test_concurrent_requests_refresh_the_token_once`).
- After the fix: 0 errors in 7,529 requests.

**Two harness issues were also fixed:**
- Paced logins take about 10 minutes and sessions idle out after 15, so `prepare.py` now refreshes every session before the suites start.
- The route label on metrics was `unknown` for routes on included routers, which broke the per-route dashboards and the confirm-latency alert. It is fixed in `pbip_common/metrics.py`, with a test.

## How to re-run
```bash
make up && make seed      # full dataset
make load                 # all suites (~20 min incl. paced sign-in of 200 customers)
# scaling: compare MODE=max throughput at --scale risk-engine=1 vs 2
docker run --rm -i --network pbip_default -v "$PWD/tests/load:/scripts" -w /scripts grafana/k6:0.57.0 run -e MODE=max -e LABEL=x1 risk.js
```
