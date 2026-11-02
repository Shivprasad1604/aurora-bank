# ADR 0006 — Keeping risk scoring inside its 150 ms budget

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

`payments_core` waits at most 150 ms for `POST /v1/score` and otherwise applies the fail-safe (SPEC 13.5). UC09-AC2 requires p99 < 150 ms at 50 req/s. The first measurement showed p50 ≈ 800 ms and p99 ≈ 4 s. Investigation found:

1. **Measurement location.** From the Windows host, Docker Desktop's port forwarding adds about 50 ms per request and saturates under concurrency. Inside the compose network the same call took about 8 ms. The budget applies inside the network, where `payments_core` calls the engine.
2. **Cold start.** Every slow request fell in the first 0.5 s. That is when each worker opens database and Redis connections, loads the ruleset and fetches the JWKS (synchronously, which blocks the event loop).
3. **Cache stampede.** Every 10 s the ruleset cache expired and all in-flight requests reloaded it at once.
4. **Commit cost.** The assessment insert and its `RiskAssessed` outbox event wait for a WAL flush, which is slow on Docker Desktop disks.

## Decision

- Measure latency **inside the compose network**: `tests/live/test_risk_live.py` runs `tests/load/risk_load.py` in a throwaway container on `pbip_default`, with a 3 s warm-up, the way k6 uses ramp-up stages. The Phase 9 k6 suite also runs in-network.
- **Warm up at start-up**: fetch the JWKS, load the active ruleset, ping Redis and open database connections before serving traffic.
- **Single-flight ruleset refresh**: one request refreshes the cache while others keep using the cached ruleset.
- **`SET LOCAL synchronous_commit = off`** for the assessment transaction only. Assessment and outbox event stay atomic. If Postgres itself crashes, the most recent assessments (within roughly `wal_writer_delay`) may be lost. The money decision is unaffected: `payments_core` persists its own copy of the band, score and assessment id on the transfer with synchronous commit.

## Result

In-network, 50 req/s for 20 s: **p50 ≈ 13 ms, p99 ≈ 82–89 ms, 0 errors** (previously p99 > 4 s).

## Consequences

- The latency SLO is verified where it matters. Host-based numbers on Windows or macOS are not representative.
- A narrow, documented durability trade-off on the assessment log. It is acceptable because the decision of record lives on the transfer.
