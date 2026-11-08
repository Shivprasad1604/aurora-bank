// SPEC §20: collect 200 events/s with p95 < 100 ms. The SDK batches (≤ 20 events / 5 s), so 200
// events/s arrive as 20 batches/s of 10 events — the shape a browser fleet produces.
import http from "k6/http";
import { check } from "k6";
import { BASE, headers, sessionFor, summaryTo, uuid, summaryTrendStats } from "./lib.js";

const PER_BATCH = 10;

export const options = {
  summaryTrendStats,
  scenarios: {
    collect: {
      executor: "constant-arrival-rate",
      rate: Number(__ENV.EVENTS_PER_S || 200) / PER_BATCH,
      timeUnit: "1s",
      duration: __ENV.DURATION || "60s",
      preAllocatedVUs: 20,
      maxVUs: 100,
    },
  },
  thresholds: { http_req_duration: ["p(95)<100"], http_req_failed: ["rate<0.005"] },
};

export default function () {
  const s = sessionFor(__VU);
  const session_id = uuid();
  const now = new Date().toISOString();
  const events = Array.from({ length: PER_BATCH }, (_, i) => ({
    event_name: i === 0 ? "session_start" : "page_view",
    session_id,
    page: ["/app", "/app/transactions", "/app/products", "/app/transfer"][i % 4],
    device_type: "desktop",
    occurred_at: now,
  }));
  const r = http.post(`${BASE}/api/collect`, JSON.stringify({ events }), { headers: headers(s) });
  check(r, { 202: (x) => x.status === 202 });
}

export const handleSummary = summaryTo("collect");
