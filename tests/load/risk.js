// SPEC §20 / UC09-AC2: risk scoring p99 < 150 ms at 50 req/s, called as payments_core calls it
// (service token, inside the compose network). MODE=max runs closed-loop for the scaling test.
import http from "k6/http";
import { check } from "k6";
import { SharedArray } from "k6/data";
import { RISK, summaryTo, summaryTrendStats } from "./lib.js";

const risk = JSON.parse(open("./.risk.json"));
const bodies = new SharedArray("bodies", () => risk.bodies);

const open_model = {
  executor: "constant-arrival-rate",
  rate: Number(__ENV.RATE || 50),
  timeUnit: "1s",
  duration: __ENV.DURATION || "60s",
  preAllocatedVUs: 30,
  maxVUs: 200,
};
const max_model = { executor: "constant-vus", vus: Number(__ENV.VUS || 40), duration: __ENV.DURATION || "45s" };

export const options = {
  summaryTrendStats,
  scenarios: { score: __ENV.MODE === "max" ? max_model : open_model },
  thresholds:
    __ENV.MODE === "max"
      ? { http_req_failed: ["rate<0.005"] }
      : { http_req_duration: ["p(99)<150"], http_req_failed: ["rate<0.005"] },
};

export default function () {
  const body = { ...bodies[(__VU * 131 + __ITER) % bodies.length] };
  // A fresh subject id per call: assessments are idempotent per subject.
  body.subject_id = `0000${__VU.toString(16).padStart(4, "0")}-${__ITER.toString(16).padStart(4, "0").slice(-4)}-7000-8000-${Date.now().toString(16).padStart(12, "0").slice(-12)}`;
  const r = http.post(`${RISK}/v1/score`, JSON.stringify(body), {
    headers: { Authorization: `Bearer ${risk.token}`, "Content-Type": "application/json" },
  });
  check(r, { 200: (x) => x.status === 200 });
}

export const handleSummary = summaryTo(__ENV.MODE === "max" ? `risk_max_${__ENV.LABEL || "x1"}` : "risk");
