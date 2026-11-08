// SPEC §20: read APIs p95 < 300 ms; recommendations p95 < 300 ms. Through nginx → BFF → services,
// as the browser calls them. Open model (constant arrival rate) so slow responses can't hide load.
import http from "k6/http";
import { check } from "k6";
import { BASE, headers, sessionFor, summaryTo, summaryTrendStats } from "./lib.js";

const RATE = Number(__ENV.RATE || 40);

export const options = {
  summaryTrendStats,
  scenarios: {
    reads: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: __ENV.DURATION || "60s",
      preAllocatedVUs: 50,
      maxVUs: 200,
    },
  },
  thresholds: {
    "http_req_duration{api:read}": ["p(95)<300"],
    "http_req_duration{api:recommendations}": ["p(95)<300"],
    http_req_failed: ["rate<0.005"],
  },
};

const READS = [
  ["/api/accounts", "read"],
  ["/api/transfers", "read"],
  ["/api/payees", "read"],
  ["/api/notifications", "read"],
  ["/api/insights/summary", "read"],
  ["/api/recommendations", "recommendations"],
];

export default function () {
  const s = sessionFor(__VU);
  const [path, api] = READS[__ITER % READS.length];
  const r = http.get(`${BASE}${path}`, { headers: headers(s), tags: { api, name: path } });
  check(r, { 200: (x) => x.status === 200 });
}

export const handleSummary = summaryTo("read_apis");
