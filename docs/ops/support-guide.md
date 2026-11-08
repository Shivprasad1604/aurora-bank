# Support guide

For first-line support and on-call engineers. Customer-facing issues come first, then platform checks. For alerts, go to the [runbooks](runbooks/README.md).

## Find a request
Every error the app shows has a **reference id**, the `trace_id`: *"Reference: 01a1b6… — quote this if you contact support."*

```bash
docker compose -f infra/compose/docker-compose.yml --env-file infra/compose/.env logs --since 2h \
  bff payments-core risk-engine intelligence | grep <reference-id>
```

The id appears in the BFF log, the service log, the event headers and the audit event for the same request. Logs never contain PII: customers appear as pseudonymous refs, and account numbers are masked.

## Common customer questions

| Customer says | What it means | What to do |
|---|---|---|
| "My payment is on hold" | Risk band HOLD (high risk, or a safety-question answer) | It sits in the analyst queue with an SLA. Analysts release or reject it from the case. Never release it from support tools. |
| "I can't send money at all" | Outgoing payments are frozen ("No, this wasn't me", or an analyst freeze) | A **supervisor** unfreezes it from the case after verifying the customer. Analysts cannot unfreeze. |
| "It says 'Returned by the receiving bank'" | The beneficiary bank rejected the payment, and the funds were reversed automatically | No action. The money is back (see the transfer's status timeline). |
| "It says the bank did not respond in time" | Network timeout: the status was checked after 30 s, then the payment was reversed | No action; the funds are returned. The customer can retry. |
| "I can only send ₹50,000 to my new payee" | Payee cooling period: a capped amount in the first 24 h | Expected (UC05-AC3). The cap lifts automatically. |
| "I didn't get the OTP" | Email delivery (Mailpit in the demo) or the code expired (5 min, 3 attempts) | Use "Resend code". Check Mailpit or the SMTP relay. |
| "The assistant can't answer" | Provider outage, or a rate limit (20/min, 100/day) | See [runbooks/assistant-errors.md](runbooks/assistant-errors.md) |
| "Delete my chat history / stop tracking me" | Privacy rights | The customer can do it themselves on **Privacy & consent**: delete conversations, withdraw consent. |

## Platform checks (on-call)
- **Health:**
  - `docker compose ps`: every service should be `healthy`;
  - locally, `curl -s localhost:8000/healthz` reaches nginx; hosted, open the Vercel URL;
  - `/auth/me` returns 401 (signed out) when the edge, the BFF and Redis are all up: `https://<app>.vercel.app/auth/me` hosted, `localhost:8000/auth/me` locally.
- **Ledger integrity:** `docker compose exec payments-worker python -m payments_core.workers reconcile` prints the counts and exits with 1 on any break. See [runbooks/reconciliation-break.md](runbooks/reconciliation-break.md).
- **Audit chain:** in **Ops → Audit log**, click **Verify chain** (compliance officer or supervisor). It recomputes the hash chain over every audit event and reports the first broken link, if any. The API is `POST /api/ops/audit/verify`.
- **Drift report on demand:** `docker compose exec risk-worker python -m risk_engine.workers drift`.
- **Demo stack hygiene:** `make demo-reset`.

## Escalation
| Severity | Examples | Who |
|---|---|---|
| P1 | Money integrity (reconciliation break), payments down, data exposure | On-call engineer, plus the security lead for data exposure. Use the [incident template](incident-template.md). |
| P2 | Fail-safe decisions above 1%, outbox lag, the assistant down | On-call engineer during working hours |
| P3 | Single customer issue, UI defect | Ticket to the product team |
