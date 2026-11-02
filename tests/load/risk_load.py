"""Open-loop load generator for POST /v1/score, run *inside* the compose network
(`docker exec -i pbip-risk-worker-1 python - < tests/load/risk_load.py`), because Docker
Desktop's host port forwarding adds ~50 ms per request on Windows/macOS.

stdin after the script: not used; config comes from environment variables.
"""

import asyncio
import json
import os
import statistics
import sys
import time

import httpx

URL = os.environ.get("URL", "http://risk-engine:8002/v1/score")
RPS = float(os.environ.get("RPS", "50"))
SECONDS = float(os.environ.get("SECONDS", "20"))
TOKEN = os.environ["TOKEN"]
BODIES = json.loads(os.environ["BODIES"])


async def main() -> None:
    lat: list[float] = []
    slow: list[tuple[float, int]] = []
    statuses: dict[int, str] = {}
    start_ref = [time.perf_counter()]
    errors = 0

    async def one(client: httpx.AsyncClient, body: dict) -> None:
        nonlocal errors
        t0 = time.perf_counter()
        r = await client.post(URL, json=body, headers={"Authorization": f"Bearer {TOKEN}"})
        lat.append(time.perf_counter() - t0)
        slow.append((round(t0 - start_ref[0], 2), round((time.perf_counter() - t0) * 1000)))
        errors += r.status_code != 200
        if r.status_code != 200:
            statuses[r.status_code] = r.text[:200]

    async with httpx.AsyncClient(timeout=5, limits=httpx.Limits(max_connections=200)) as client:
        # Warm-up (not measured): 3 s at the target rate, like a k6 ramp-up stage.
        warm = [
            asyncio.create_task(one(client, BODIES[i % len(BODIES)])) for i in range(int(RPS * 3))
        ]
        for _ in range(int(RPS * 3)):
            await asyncio.sleep(1 / RPS)
        await asyncio.gather(*warm)
        lat.clear()
        slow.clear()
        start = time.perf_counter()
        start_ref[0] = start
        tasks = []
        n = int(RPS * SECONDS)
        for i in range(n):
            tasks.append(asyncio.create_task(one(client, BODIES[i % len(BODIES)])))
            await asyncio.sleep(max(0.0, (i + 1) / RPS - (time.perf_counter() - start)))
        await asyncio.gather(*tasks)
        elapsed = time.perf_counter() - start
    q = statistics.quantiles(lat, n=100)
    json.dump(
        {
            "n": len(lat),
            "errors": errors,
            "rps": round(len(lat) / elapsed, 1),
            "p50_ms": round(q[49] * 1000, 1),
            "p95_ms": round(q[94] * 1000, 1),
            "p99_ms": round(q[98] * 1000, 1),
            "slowest": sorted(slow, key=lambda x: -x[1])[:12],
            "error_samples": statuses,
        },
        sys.stdout,
    )


asyncio.run(main())
