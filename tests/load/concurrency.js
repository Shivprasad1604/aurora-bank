// SPEC §20: 200 concurrent sessions, error rate < 0.5%. Each VU is a distinct signed-in customer
// (from prepare.py) browsing like a person: a page's reads, then a think time.
import http from "k6/http";
import { check, sleep } from "k6";
import { BASE, headers, sessions, summaryTo, summaryTrendStats } from "./lib.js";

const VUS = Math.min(Number(__ENV.VUS || 200), sessions.length);

export const options = {
  summaryTrendStats,
  scenarios: { browse: { executor: "constant-vus", vus: VUS, duration: __ENV.DURATION || "2m" } },
  thresholds: { http_req_failed: ["rate<0.005"], checks: ["rate>0.995"] },
};

const PAGES = [
  ["/api/accounts", "/api/notifications", "/api/insights/summary", "/api/recommendations"],
  ["/api/accounts", "/api/transfers"],
  ["/api/payees"],
];

export default function () {
  const s = sessions[(__VU - 1) % sessions.length];
  const page = PAGES[__ITER % PAGES.length];
  const responses = http.batch(
    page.map((p) => ["GET", `${BASE}${p}`, null, { headers: headers(s), tags: { name: p } }]),
  );
  for (const r of responses) check(r, { 200: (x) => x.status === 200 });
  sleep(2 + Math.random() * 3);
}

export const handleSummary = summaryTo("concurrency");
