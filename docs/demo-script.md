# Demo script (~12 minutes)

A walkthrough of PBIP for an audience (SPEC §26). All data is synthetic, and Aurora Bank is fictional.

**Before you start:**
- Bring the stack up with `make up-all`, then seed it with `make seed` on a fresh stack.
- Run `make demo-reset` to clear held payments and freezes left by earlier runs.
- Open the browser windows below.
- Have `infra/keycloak/dev-credentials.md` ready for the passwords and TOTP secrets. Any TOTP app works, or `oathtool --totp -b <secret>`.

| Window | URL | Who |
|---|---|---|
| Customer | http://localhost:8000/app | asha.verma, then priya.nair and vikram.singh (private windows) |
| Staff | http://localhost:8000/ops | ana.analyst, sam.supervisor |
| Grafana | http://localhost:3000 | admin |
| Mailbox | http://localhost:8025 | OTP and alert emails (the dev OTP inbox is also shown in the app) |

---

### 1. Customer insights and the assistant — Asha (2 min)
1. Sign in as **asha.verma** with password + TOTP. *Point out that there are no tokens in the browser: the session is a `__Host-` HttpOnly cookie.*
2. **Home:**
   - balances and recent transactions;
   - spending this month vs last;
   - financial health score with its 3 factors;
   - 3 recommendations, each with its reason ("Because…").
3. Open **Ask Aurora**:
   - "How much did I spend on dining last month?" The answer streams in, quoting amounts from her transactions.
   - "Can I afford a personal loan of 3 lakh?" It returns an EMI quote from the loan tool, with an educational disclaimer.
   - *Point out that the assistant is read-only, and that every number is checked against tool results.*

### 2. Payee and payments — Asha (2 min)
1. **Payees → Add payee** with an internal account: the name check shows **match**, then a 6-digit OTP (dev inbox) puts the payee in its cooling period.
2. **Transfer ₹500** to them: review → OTP → **Completed**. Status updates live over SSE.
3. **Transfer to an external bank**: it shows *Sent to the receiving bank*, then **Completed** a few seconds later, live.

### 3. A scam in progress — Priya (1.5 min)
1. Run `make demo-scam`, or do it live as **priya.nair**:
   - add a payee with a wrong name, so the **no-match** warning needs a second confirmation;
   - send **₹1,80,000** to an existing payee.
2. The **safety questions** appear. Answer "Yes, someone contacted me unexpectedly". After the OTP the payment is **On hold for a safety check**.

### 4. The analyst's case — Ana and Sam (2 min)
1. Sign in to Ops as **ana.analyst**. **Alerts & cases** shows the ₹1,80,000 alert with its SLA timer. The customer appears as initials only.
2. Open the case:
   - reason codes and the **SHAP contribution chart**;
   - device history;
   - the transfer timeline.
3. Add a note, mark it as a scam, and **reimburse**. The reimbursement goes to **pending approval** (maker-checker).
4. **sam.supervisor** approves it. The money is posted from the fraud write-off account through the ledger, and every step appears in the case timeline and the audit log.

### 5. Account takeover — Vikram (1.5 min)
1. Run `make demo-ato`. It replays the takeover:
   - a sign-in from a new device;
   - a new payee (a mule account);
   - a ₹45,000 payment, which the engine **blocks or holds**.
2. Sign in as **vikram.singh** → **Security centre** → "Was this you?" → **No, this wasn't me**. **Outgoing payments are frozen** within 5 s, and a high-priority case opens.

### 6. Ops dashboards (1.5 min)
- **Fraud monitoring:**
  - alert volumes;
  - decisions by band;
  - model health: champion vs challenger and drift (PSI).
- **Behaviour analytics:** segments, spend heatmap, transfer funnel. *Each chart has a "View as table" toggle.*
- **Recommendation performance:** CTR and conversion vs the baseline.
- **Assistant analytics:** turns, guardrail triggers and feedback.

### 7. Rule governance and models — Ana and Sam (1 min)
1. Ana opens **Rules & models**:
   - drafts a rule, e.g. *amount > ₹1,00,000 and payee age < 1 day → HOLD*;
   - **backtests** it on labelled history (precision, recall, alert volume);
   - submits it.
2. Sam **approves** it, and a new ruleset version is active. *A maker cannot approve their own rule.*
3. Show **champion vs challenger** (the shadow model never affects decisions). Promotion is also maker-checker.

### 8. Engineering (1 min)
1. **Grafana:** "Platform overview" and "Risk engine".
2. Stop the risk engine with `docker stop pbip-risk-engine-1`, then make a small payment. The **fail-safe** decision is visible on the dashboard, and payments never fail open.
3. Restart it with `docker start pbip-risk-engine-1`.
4. **Ops → Audit log → Verify chain**: the hash chain is intact.
5. Mention the CI run (lint, types, tests, scans, SBOM, signed images) and the reports under `docs/testing/`.

**After the demo:** run `make demo-reset`.
