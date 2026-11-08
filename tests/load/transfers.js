// SPEC §20: transfer confirm p95 < 800 ms at 30 transfers/s. Each iteration is a real customer
// flow: create (risk-scored) → safety questions if asked → OTP from the dev inbox → confirm.
// ₹1 internal transfers, so the ledger and risk path are measured, not the mock network.
import http from "k6/http";
import { check } from "k6";
import { Counter, Trend } from "k6/metrics";
import { BASE, headers, sessions, summaryTo, uuid, summaryTrendStats } from "./lib.js";

const confirmDuration = new Trend("transfer_confirm_duration", true);
const outcomes = new Counter("transfer_outcomes");
const paying = sessions.filter((s) => s.payee_id);

export const options = {
  summaryTrendStats,
  scenarios: {
    transfers: {
      executor: "constant-arrival-rate",
      rate: Number(__ENV.RATE || 30),
      timeUnit: "1s",
      duration: __ENV.DURATION || "60s",
      preAllocatedVUs: Math.min(60, paying.length),
      // One session per VU: the dev OTP inbox is per session, so codes never cross flows.
      maxVUs: paying.length,
    },
  },
  thresholds: {
    transfer_confirm_duration: ["p(95)<800"],
    "http_req_failed{step:confirm}": ["rate<0.005"],
  },
};

export default function () {
  const s = paying[(__VU - 1) % paying.length];
  const created = http.post(
    `${BASE}/api/transfers`,
    JSON.stringify({
      source_account_id: s.account_id,
      payee_id: s.payee_id,
      amount: { amount_minor: 100, currency: "INR" },
      reference: "k6",
    }),
    { headers: headers(s, { "Idempotency-Key": uuid() }), tags: { step: "create" } },
  );
  if (!check(created, { "created 201": (r) => r.status === 201 })) {
    outcomes.add(1, { outcome: `create_${created.status}` });
    return;
  }
  let t = created.json();
  if (t.next_action === "QUESTIONNAIRE") {
    const q = http.post(
      `${BASE}/api/transfers/${t.id}/questionnaire`,
      JSON.stringify({ asked_to_move_money: false, contacted_unexpectedly: false, promised_returns: false }),
      { headers: headers(s), tags: { step: "questionnaire" } },
    );
    t = q.json();
  }
  if (t.next_action !== "OTP") {
    outcomes.add(1, { outcome: `no_otp_${t.status}` });
    return;
  }
  const inbox = http.get(`${BASE}/api/dev/otp-inbox`, { headers: headers(s), tags: { step: "otp" } }).json();
  // This VU's newest confirm code is for this transfer (its iterations run one at a time).
  const otp = (inbox.items || [])
    .filter((i) => i.purpose === "TRANSFER_CONFIRM")
    .sort((a, b) => String(b.at).localeCompare(String(a.at)))[0];
  if (!otp) {
    outcomes.add(1, { outcome: "otp_missing" });
    return;
  }
  const confirmed = http.post(`${BASE}/api/transfers/${t.id}/confirm`, JSON.stringify({ otp: otp.code }), {
    headers: headers(s, { "Idempotency-Key": uuid() }),
    tags: { step: "confirm" },
  });
  confirmDuration.add(confirmed.timings.duration);
  check(confirmed, { "confirmed 200": (r) => r.status === 200 });
  outcomes.add(1, { outcome: confirmed.status === 200 ? confirmed.json().status : `confirm_${confirmed.status}` });
}

export const handleSummary = summaryTo("transfers");
