// Shared helpers for the k6 suites (run inside the compose network by `make load`).
import { SharedArray } from "k6/data";

export const BASE = __ENV.BASE || "http://web:8000";
export const RISK = __ENV.RISK || "http://risk-engine:8002";

/** Report p99 too (SPEC targets use p95 and p99). */
export const summaryTrendStats = ["avg", "min", "med", "max", "p(90)", "p(95)", "p(99)"];

// Sessions made by tests/load/prepare.py (password + TOTP logins; k6 cannot do MFA).
export const sessions = new SharedArray("sessions", () => JSON.parse(open("./.sessions.json")));

export function sessionFor(i) {
  return sessions[i % sessions.length];
}

export function headers(s, extra = {}) {
  return { Cookie: s.cookie, "X-CSRF-Token": s.csrf, "Content-Type": "application/json", ...extra };
}

export function uuid() {
  // RFC 4122 v4 from Math.random: fine for idempotency keys in a load test.
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === "x" ? r : (r & 0x3) | 0x8).toString(16);
  });
}

/** Writes the end-of-test summary as JSON for docs/testing/performance-report.md. */
export function summaryTo(name) {
  return (data) => ({
    stdout: `\n${name}: ${JSON.stringify(
      Object.fromEntries(
        Object.entries(data.metrics)
          .filter(([k]) => /duration|failed|iterations|http_reqs|checks/.test(k))
          .map(([k, v]) => [k, v.values]),
      ),
    )}\n`,
    [`/results/${name}.json`]: JSON.stringify(data, null, 2),
  });
}
