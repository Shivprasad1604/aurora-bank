"""Open-loop HTTP load generator run *inside* the compose network (see risk_load.py for why).

Config (environment):
  REQUESTS  JSON list of {"method", "url", "headers", "body"}; used round-robin
  RPS       target request rate (default 10)
  SECONDS   measured duration (default 20); a 3 s warm-up at the same rate is not measured
  OK        expected status code (default 200)
Prints one JSON line: {"n", "errors", "p50_ms", "p95_ms", "p99_ms", "achieved_rps", "statuses"}.
"""

import asyncio
import json
import os
import statistics
import sys
import time

import httpx

REQUESTS = json.loads(os.environ["REQUESTS"])
RPS = float(os.environ.get("RPS", "10"))
SECONDS = float(os.environ.get("SECONDS", "20"))
OK = int(os.environ.get("OK", "200"))


async def main() -> None:
    lat: list[float] = []
    statuses: dict[int, str] = {}
    errors = 0

    async def one(client: httpx.AsyncClient, i: int) -> None:
        nonlocal errors
        spec = REQUESTS[i % len(REQUESTS)]
        t0 = time.perf_counter()
        r = await client.request(
            spec["method"], spec["url"], headers=spec.get("headers"), json=spec.get("body")
        )
        lat.append(time.perf_counter() - t0)
        if r.status_code != OK:
            errors += 1
            statuses[r.status_code] = r.text[:200]

    async with httpx.AsyncClient(timeout=5, limits=httpx.Limits(max_connections=200)) as client:
        warm = int(RPS * 3)
        tasks = []
        for i in range(warm):
            tasks.append(asyncio.create_task(one(client, i)))
            await asyncio.sleep(1 / RPS)
        await asyncio.gather(*tasks)
        lat.clear()
        errors = 0
        start = time.perf_counter()
        tasks = []
        n = int(RPS * SECONDS)
        for i in range(n):
            tasks.append(asyncio.create_task(one(client, warm + i)))
            await asyncio.sleep(max(0.0, (i + 1) / RPS - (time.perf_counter() - start)))
        await asyncio.gather(*tasks)
        elapsed = time.perf_counter() - start
    q = statistics.quantiles(lat, n=100)
    sys.stdout.write(
        json.dumps(
            {
                "n": len(lat),
                "errors": errors,
                "p50_ms": round(q[49] * 1000, 1),
                "p95_ms": round(q[94] * 1000, 1),
                "p99_ms": round(q[98] * 1000, 1),
                "achieved_rps": round(len(lat) / elapsed, 1),
                "statuses": statuses,
            }
        )
        + "\n"
    )


asyncio.run(main())
