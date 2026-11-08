# Aurora Bank (PBIP) — Presentation brief

> **Who this file is for.** (1) A student who must present this project and needs to understand it well enough to speak about it, and (2) any AI assistant that will turn this file into a speaking script, slides or a Q&A sheet.
>
> **How to use it with an AI.** Paste the whole file and add: *"Write a [N]-minute presentation script for [audience: college faculty / classmates / technical panel]. Use the structure in section 15, keep spoken sentences short, mark demo steps as [DEMO], and use only facts from this file. Add speaker notes and a list of likely questions."* Everything below was checked against the project's own documents and test reports. Section 13 lists what is *not* finished or *not* proven, and a script must not claim more than this file does.
>
> **What not to say.** Aurora Bank is a **fictional, simulated bank**. All customers, balances and transactions are **synthetic**. Nothing here moves real money or is a real financial product. Never describe it as a real bank or as production-ready.

---

## 1. The project in one minute

**Name:** PBIP — a simulated retail-banking platform under the fictional brand **"Aurora Bank"** (customer app) and **"Aurora Ops"** (staff app).

**One-sentence pitch:** *A working bank simulation that moves money safely, stops fraud in real time, understands its customers, and answers their questions with an AI assistant — with a customer website and a staff website on top.*

**What it shows, in three layers:**
1. **Payments and fraud prevention** — a double-entry ledger, safe money transfers with one-time passwords (OTP), and a real-time fraud engine that scores every transfer, explains its decision in plain language, and lets staff review cases.
2. **Customer intelligence** — spending insights, a financial health score, customer segments, and product recommendations (loans, investments, savings, insurance) with reasons; plus an **AI banking assistant** that only reads the customer's own data.
3. **Two web apps** — a customer area (`/app`) and a staff area (`/ops`) in one React application.

**Why it matters (the problem it addresses):** Banks must (a) never lose or duplicate money, (b) stop scams and account takeovers without blocking honest customers, (c) treat personal data carefully, and (d) be able to *explain* automated decisions. This project builds all four, end to end, and proves them with automated tests.

**Scale of the work:** built in 10 phases (0–9); roughly 580 files in the repository; about 950 automated back-end tests plus front-end tests and browser journeys; 83 protected API routes checked by an access-control matrix.

---

## 2. Scope: what is and is not included

**Included (use cases, as named in the project specification):**

| Code | Use case | Plain meaning |
|---|---|---|
| UC-05 | Manage payees | Add a person/account you can pay; name check; OTP; cooling period |
| UC-04 | Transfer money | Own-account, to another Aurora customer, or to another bank |
| UC-09 | Fraud detection | Real-time risk score for every transfer (full depth) |
| UC-10 | Fraud alert management | Alerts, customer "Was this you?", analyst cases, SLAs |
| UC-11 | Customer behaviour analytics | Consent-based usage analytics, segments, dashboards |
| UC-12 | Recommendations | Products suggested with reasons (includes UC-06 Loans, UC-07 Investments) |
| UC-08 | AI banking assistant | Chat assistant that answers from the customer's own data |

**Deliberately out of scope (say this openly):** real payment networks, real SMS/email (emails are mocked by a local mailbox tool), cards, customer onboarding/KYC (customers are pre-created), real investment orders, loan disbursement (applications stop at "submitted"), scheduled/recurring transfers.

---

## 3. The people (roles)

| Role | What they can do |
|---|---|
| **Customer** | See their own accounts, payees, transfers, alerts, products, assistant, privacy settings. Nothing else. |
| **Fraud analyst** | Work the alert queue and assigned cases; draft fraud rules and test them (backtest). |
| **Fraud supervisor** | Everything an analyst can, plus approve high-value case closures, unfreeze accounts, approve/retire rules, promote models. |
| **Data analyst** | See aggregated, pseudonymised behaviour, recommendation and assistant analytics. |
| **Compliance officer** | Read-only audit log, case history, rule and model history. |

**Key rule — maker-checker:** for the riskiest actions (activating a fraud rule, promoting a model, closing a case over ₹1,00,000) the person who *proposes* a change can never be the person who *approves* it, and the approver must be a supervisor. This is the "four-eyes principle" banks use.

---

## 4. What the customer sees (customer area `/app`, 8 pages)

1. **Home** — total balance, account cards, "Needs your attention" (alerts, held payments), recent transactions, spending this month vs last by category, income vs spend (6 months), financial health score with three factors, recommended products with reasons.
2. **Transactions** — search, filters, details, CSV export.
3. **Payees** — add a payee in steps (details → name check → warnings → OTP → done); new payees are in a **cooling period**; delete.
4. **Transfer** — a guided wizard: from → to → amount → review (fees, name-check result, risk message) → safety questions if needed → OTP → **live status**. History with status timeline.
5. **Security centre** — "Was this you?" alerts, freeze outgoing payments, scam-safety tips.
6. **Products** — Loans (EMI calculator, eligibility, apply), Investments (8-question risk profile, suitable products), Savings, Insurance.
7. **Assistant** — floating chat on every page plus a full page; shows what it is doing ("Checking your balances…"), suggested questions, thumbs up/down.
8. **Privacy & consent** — switches per purpose (analytics, personalisation, assistant history), history, "download my data".

## 5. What staff see (Aurora Ops `/ops`, 7 pages, filtered by role)

1. **Fraud monitoring** — open alerts by priority, SLA breaches, value held, value prevented, false-positive rate, mean time to resolve, how many decisions used the fail-safe; charts of alerts, top reasons, model health and drift.
2. **Alert queue & case workbench** — priority and SLA timers, masked customer details ("reveal" needs a reason and is audited), reason codes, case timeline and actions.
3. **Rules & models console** — rule versions, draft → **backtest** → submit → supervisor approval; champion vs challenger model comparison and promotion.
4. **Behaviour analytics** — customer segments, spending heatmaps, engagement, transfer funnel.
5. **Recommendation performance** — impressions, click-through, conversion, offline evaluation.
6. **Assistant analytics** — usage, categories, tools used, latency, guardrail triggers, satisfaction.
7. **Audit log** — search, entity history, tamper-evidence check, export.

**Look and feel (done in the final stage):** a branded Aurora logo mark, a light customer area with icon navigation and a gradient balance card, and a **dark navy staff area** so staff can never confuse it with the customer area. Aurora-branded sign-in page. Designed with accessibility in mind (labelled controls, keyboard support, visible focus, colour is never the only signal).

---

## 6. How it works — architecture (explain simply)

```
Browser (React app: /app customers, /ops staff)
   │  only a secure session cookie — no tokens stored in the browser
   ▼
BFF ("backend for frontend", FastAPI)  ── sign-in via Keycloak (password + authenticator code)
   │  sessions, CSRF protection, rate limits, role checks
   ├──► payments_core  — accounts, ledger, payees, transfers, OTP, alerts, cases, audit
   │        │  asks, for every transfer ──► risk_engine (fraud scoring, rules, ML model)
   │        └─ mock external bank network (behaves like a separate system)
   └──► intelligence   — consent, analytics, segments, recommendations, AI assistant
Redis (events, fast features, sessions, rate limits)   PostgreSQL (all data)   MLflow (models)   Mailpit (fake email)
```

**Services:** `bff` (the only thing the browser talks to), `payments_core` (money), `risk_engine` (fraud), `intelligence` (analytics + assistant), plus background workers for events and scheduled jobs.

**Technology (and why):** Python 3.12 + FastAPI (fast, typed APIs); PostgreSQL (reliable ledger, plus pgvector for assistant search); Redis (fast features, queues, sessions); Keycloak (industry-standard sign-in with authenticator-app codes); LightGBM + SHAP (the fraud model and its explanations); scikit-learn (segments, recommendations); React + TypeScript + Vite (web app); Docker (everything runs as containers).

**Design principles worth mentioning:**
- **Layers:** API → application logic → pure business "domain" ← infrastructure. The domain code has no database code, so it is easy to test. An automated check (import-linter) enforces this.
- **Contracts first:** every API and event is described in a file (OpenAPI/JSON Schema) before it is built; the web app's API client is *generated* from those contracts.
- **Events with the "outbox" pattern:** when money moves, the event is written in the *same database transaction*, then a relay publishes it to Redis Streams. So an event is never lost and never published for a payment that did not happen. Consumers are idempotent (processing twice has no extra effect) and failed messages go to a dead-letter queue after 5 tries.

---

## 7. The money engine (how the bank never loses a rupee)

- **Money is never a decimal or float.** It is whole **paise** (integer minor units) plus a currency. Floats are rejected with an error.
- **Double-entry ledger:** every payment is a *journal* of entries where total debits equal total credits. Journals and entries are **insert-only** (the application's database role cannot update or delete them). Balances change only through the ledger service inside a database transaction, with rows locked in a fixed order to avoid deadlocks.
- **Idempotency:** sending the same payment request twice (double-click, retry) creates **one** transfer. Tested with 50 simultaneous identical requests → exactly one transfer and one journal; the same key with a different body is rejected.
- **No negative balances:** tested with 100 simultaneous debits.
- **Transfer lifecycle (state machine):** initiated → risk scored → awaiting OTP → authorised → (held) → funds reserved → sent to network → posted → completed (or cancelled / blocked / reversed). Illegal jumps are impossible.
- **External transfers are asynchronous:** if the (mock) receiving bank rejects or times out (30 s), the transfer is **reversed within 60 s** and the customer is notified. Tested.
- **Limits (seeded):** ₹2,00,000 per transaction; ₹5,00,000 per day; 50 transfers a day; a new payee ("cooling") is capped at ₹50,000 in 24 hours. Internal transfers are free; external ones carry a small fee plus 18% GST.
- **OTP rules:** 6 digits, stored only as a keyed hash, bound to *that* transfer, amount and payee, expires in 5 minutes, 3 wrong attempts cancel the transfer.
- **Reconciliation:** a job checks that all journals balance and balances equal the sum of entries; it detects a deliberately corrupted journal in tests.
- **Audit log:** every state change is recorded in a **hash-chained** log (each entry includes a hash of the previous one) so tampering is detectable; staff can verify the chain in the UI.

## 8. The fraud engine (the technical highlight)

**What happens on every transfer:** the payments service asks the risk engine for a score within **150 ms**. The engine combines **rules** and a **machine-learning model**, returns a score from **0 to 1000**, and gives the **top 3 reasons in plain language**.

| Score | Band | What happens |
|---|---|---|
| 0–299 | ALLOW | Proceeds normally |
| 300–599 | STEP_UP | Extra checks (safety questions, OTP) |
| 600–849 | HOLD | Funds held; alert created; analyst reviews |
| 850–1000 | BLOCK | Stopped; critical alert |

**Scoring formula:** `score = max(hard-floor from rules, round(0.4 × rule score + 0.6 × model score))`.

**Signals (online features from Redis):** how big the amount is versus the customer's usual (90-day 95th percentile), transfers in the last 10 min / 1 h / 24 h, how much of the balance is leaving, how old the payee is, whether it is the first payment to that payee, name-check result, how many other customers reported the payee, new device or new city, distance from the usual location, failed logins, night-time use.

**Example rules (a safe JSON rule language, no code execution):** amount > 5× usual → +300; 3+ failed logins → +250; new device and first payment to payee → +250; 5+ transfers in 10 minutes → +300; draining more than 80% of the balance within an hour → +400; payee reported by 2+ customers → at least HOLD; customer answered "yes" to a scam-risk question → at least HOLD.

**The eight scam/fraud scenarios it is tested against** (each has a replayable fixture): (1) account takeover, (2) "safe account" impersonation scam, (3) mule payee, (4) rapid-fire small transfers, (5) slow-burn romance/investment scam, (6) large amount to an existing payee at an unusual hour, (7) night-time drain after a password change, (8) *subtle* fraud (normal amount, new device only). Each must produce the expected band and a reason naming the trigger.

**The model:** LightGBM, trained on synthetic data with a **time-based split** (months 1–4 train, month 5 validation, month 6 test — no peeking at the future), calibrated probabilities, tracked in MLflow. Test-set results (60 fraud cases in 5,332 transfers):

| Measure | Result |
|---|---|
| PR-AUC | 0.98 |
| Recall at 2% false-positive rate | 1.00 (requirement: ≥ 0.80) |
| Actual false-positive rate at the operating point | 0.5% |
| Prediction latency (99th percentile) | 0.14 ms |

Baselines on the same test set: rules only PR-AUC 0.78 / recall 0.75; Isolation Forest 0.58 / 0.68; logistic regression 0.98 / 1.00. **Be honest:** a simple logistic regression scores about the same on this *synthetic* data, so these numbers show the pipeline works, not that real-world fraud would be this easy. The operating threshold is chosen with a cost model (a missed fraud is treated as 50× worse than a false alert).

**Explainability:** every decision stores the score, band, reasons, a snapshot of the features, the model version and the rule-set version, so any decision can be reproduced and explained later. Reasons are written in plain language with real numbers (e.g. "Amount is 12× larger than your usual payments").

**Governance (how changes are controlled):**
- **Rules:** analyst drafts → **backtest** against the last 30 days of stored decisions (shows alerts added/removed) → supervisor approves (maker ≠ checker) → new version; rollback also needs approval.
- **Models:** a new model first runs as a **challenger in shadow mode** — it is scored on every request but **never affects decisions** — then a supervisor compares it with the champion and promotes it.
- **Drift:** a nightly check (PSI) flags if live data drifts from what the model was trained on.
- **Fairness check:** false-positive rate by customer persona; the model card honestly **flags** that the ratio between the highest and lowest group (2.9) exceeds the 1.5 guideline and says to review before promotion.

**Fail-safe (never fail open on money):** if the risk engine is slow or down, the payments service uses a safe default: small payments to old payees are allowed (and scored later), mid-size ones need step-up checks, large ones are **held**. A circuit breaker avoids hammering a failing service. Tested by actually stopping the risk engine.

**Alert handling:** "Not me" on an alert **freezes outgoing payments within 5 seconds** and raises the alert to critical; "It was me" releases a held payment only if its score is under 750. SLAs: critical = 15 min pick-up / 2 h resolve; high 1 h / 8 h; medium 4 h / 24 h; a breach escalates to a supervisor. Case outcomes become **labels used to retrain** the model.

## 9. Customer intelligence

- **Consent first:** analytics only run if the customer agrees; withdrawing stops collection within a minute and raw events are deleted within 24 hours. Events never contain names, account numbers, emails, phones or typed text; IPs are truncated; customer ids are replaced by a keyed pseudonym.
- **Categorisation** of transactions into about 19 categories (groceries, dining, rent, EMI, etc.).
- **Behaviour profile:** income, regularity, savings rate, balance trend, idle balance, engagement, and a **financial health score (0–100)** from savings rate, spending stability and emergency buffer.
- **Segmentation:** K-Means (k chosen between 4 and 6) found **5 segments** with silhouette 0.33 (requirement ≥ 0.25), given readable names such as "Young digital spenders" or "Steady salaried savers".
- **Recommendations:** all products → **eligibility rules** → **suitability rules** (a product's risk must not exceed the customer's risk level) → transparent weighted score → business rules → each recommendation shows **reasons quoting the customer's real numbers**. Without consent, only non-personalised products are shown and labelled so.
  - Loans (personal, home, car, education): age 21–60, regular income, **FOIR** (existing + new EMI ÷ monthly income) ≤ 50% (55% for high incomes). EMI formulas are tested against 15 reference cases to the paisa.
  - Investments: an 8-question risk profile → Conservative … Aggressive, with matching products and disclaimers.
  - Offline evaluation: precision@3 of 0.1325 vs 0.1129 for a "most popular" baseline → the pipeline beats the baseline.

## 10. The AI banking assistant

- **What it answers:** "What is my balance?", "How much did I spend last month?", "What did I spend on dining in September?", "Show unusual expenses", "Can I afford a personal loan of 3 lakh?", "Suggest investment options", "Why was my payment held?", "How do I add a payee?".
- **How it works:** a language model that can call **8 read-only tools** (balances, transaction search, spending summary, unusual transactions, recommendations, loan affordability, alerts/transfer status, and knowledge-base search over 18 help articles using vector search). The system checks every number in the answer against the tool results.
- **Safety rules:** (1) **read-only** — it has no tool that moves money and it links to the transfer page instead; (2) the customer's identity always comes from the **session**, never from anything the model says; (3) personal details (account numbers, emails, phones, Aadhaar/PAN-like patterns) are **redacted before text reaches the model**; (4) tool results and help text are marked as data, not instructions, to resist **prompt injection**; (5) no web access.
- **Evaluation:** a 50-question golden set and a 20-attack injection suite. With the built-in test model: tool selection 100%, numeric correctness 100%, groundedness 100%, 0 of 20 attacks succeeded. **Not yet run against a real hosted model** (see section 13).
- **Providers:** pluggable — Anthropic, any OpenAI-compatible service (tested once with Google's Gemini through its OpenAI-compatible endpoint: answers in about 4–5 seconds, from real data), or a built-in deterministic model used for tests and as the demo default.

## 11. Security and privacy (what to emphasise)

- **Sign-in:** Keycloak with password **plus** authenticator-app (TOTP) code; brute-force lockout.
- **No tokens in the browser:** the server keeps the session; the browser only holds a `__Host-` cookie that is `HttpOnly`, `Secure`, `SameSite=Strict`. Every state-changing request needs a **CSRF token**; requests from other websites are refused.
- **Access control:** checked at the BFF and again in each service; every query is scoped to the caller; other people's records return "not found" (404), not "forbidden". An automated matrix tests every route for every role (83 routes).
- **Data protection:** account numbers and contact data are **encrypted at rest** (AES-256-GCM); logs mask sensitive fields; staff screens show masked data and every "reveal" is audited; personal data is never in the clickstream.
- **Hardening:** strict content-security-policy, security headers, rate limits (for example 10 transfers a minute, 5 payee adds an hour, assistant 20 a minute), non-root containers.
- **Scans on the final build:** static analysis, dependency and container scans reported no high or critical findings (a couple of documented, unfixable library exceptions); secret scanning found nothing. A threat model (STRIDE), an OWASP ASVS Level 2 checklist and an OWASP Top-10-for-LLM mapping are in the docs.

## 12. Data, testing and quality evidence

**Synthetic data (deterministic, seed 42):** 1,000 customers (six personas: young professional, family, student, small trader, retiree, high earner), about 1,259 accounts, about 228,000 transactions over 6 months, about 30,900 transfers, about 5,300 payees, about 155,000 logins, about 737,000 clickstream events, and **500 labelled fraud transfers (about 1.7%)** across the 8 scenarios.

**Automated testing:** roughly 950 back-end tests (unit, property-based, concurrency, API, security), about 70 front-end unit tests, and 8 browser journeys (Playwright) with accessibility checks. Every acceptance criterion (about 50) is tagged to a test and listed in `docs/testing/ac-traceability.md`. Highlights: 50 concurrent identical requests → one transfer; 100 concurrent debits → never negative; all 8 fraud scenarios produce the expected band; no recommendation ever breaks eligibility or suitability.

**Resilience drill (3 of 3 pass):** risk engine down → fail-safe then deferred scoring; Redis restarted while an event was waiting → outbox drains; network timeout → transfer reversed and funds returned. Backup and restore drill completed (88 MB dump: backup 23 s, restore 29 s, integrity checks passed).

**Performance (measured on the author's laptop, not a server):** read APIs p95 47 ms; recommendations p95 23–29 ms; analytics collector p95 33 ms; 100 concurrent sessions with 0 errors. **Targets missed on this laptop:** risk-scoring p99 581 ms (target 150 ms), transfer throughput 5.7 per second (target 30), 200 concurrent sessions. The analysis blames CPU saturation on a laptop (the database was idle) but this was not re-measured on better hardware.

**Observability built:** structured logs with trace ids, Prometheus metrics, Grafana dashboards, 9 alert rules with runbooks.

## 13. Honest limitations (a script must not hide these)

1. **Fictional and simulated.** Synthetic data only; no real payment network, SMS or email.
2. **Fraud metrics are on synthetic data** with known scenarios; they will look better than real-world results. A simple baseline matches the model here.
3. **Fairness flag:** the false-positive-rate ratio across personas (2.9) is above the 1.5 guideline; the model card says to review before promotion.
4. **Performance targets** for risk-scoring speed, transfer throughput and 200 sessions were **not met on the author's laptop**.
5. **GitHub CI pipelines are written but have never run** (the repository has no remote yet).
6. **The assistant has not been evaluated against a real hosted model.** The free Gemini key allows only about 20 requests per day, which testing used up. The demo defaults to the built-in model (rule-based, still answers from the customer's own data).
7. **Hosting is a demo setup**, not production: see section 14.
8. Some documentation gaps remain (generated API pages, column-level data dictionary text, older screenshots).

## 14. How the live demo is hosted — and what the presenter must know

**Layout:** the website is on **Vercel** (free); the whole backend (databases, services, sign-in server, AI assistant) runs in **Docker on the project owner's Windows laptop**; a free **Cloudflare quick tunnel** connects the two. The public address is **https://barclaysaura.vercel.app**.

**Consequences for the presenter:**
- The site **only works while the owner's laptop is on**, awake and running `demo-start.bat`. Before the talk, run it, wait for the line `READY: open https://barclaysaura.vercel.app`, and keep the window open.
- The tunnel address is temporary and can change. The start script updates Vercel automatically; a watchdog replaces a dropped tunnel and redeploys (about 2 minutes of downtime). College Wi-Fi may block the tunnel — a phone hotspot is the fallback.
- **Sign-in needs a code from an authenticator app** (Google/Microsoft Authenticator, etc.) loaded with the demo user's secret. The passwords and secrets are in `infra/keycloak/dev-credentials.md` on the owner's laptop (git-ignored; never put them in slides).
- **Payment OTPs arrive as emails in "Mailpit" at `http://localhost:8025` — that page opens only on the owner's laptop.** So either present from the owner's laptop (second browser tab on Mailpit), or have the owner read the code out or share their screen, or use a recorded video for that step. This is deliberate: it keeps OTPs from being readable by anyone else.
- Hold a **backup plan**: a screen recording or screenshots of the demo, in case the network fails.
- The assistant uses the built-in model by default. Switching to Gemini (steps in `docs/ops/demo-checklist.md`) should only be done just before presenting because of the daily quota.

## 15. Suggested talk structure (for the script)

| # | Segment | ~Time (for a 12-minute talk) | Key message |
|---|---|---|---|
| 1 | Hook and problem | 1 min | Banks must never lose money, must stop fraud, and must explain decisions |
| 2 | What we built (overview, two apps) | 1 min | Payments + fraud + intelligence + assistant, all simulated |
| 3 | Architecture in one picture | 1.5 min | Browser → BFF → services; events via outbox; Postgres/Redis |
| 4 | **Live demo** | 4–5 min | See section 16 |
| 5 | Fraud engine deep-dive | 1.5 min | Rules + ML, 0–1000, plain-language reasons, maker-checker, fail-safe |
| 6 | Safety, security and privacy | 1 min | Encryption, no tokens in browser, consent, audit chain |
| 7 | Evidence: tests, results, honest limits | 1 min | Tested, measured, and open about gaps |
| 8 | Close and questions | 0.5 min | What was learned; what comes next |

Adjust for 5-, 10- or 20-minute versions by shortening the demo or the fraud deep-dive.

## 16. Live demo walkthrough ([DEMO] steps with expected results)

*Customers:* `asha.verma` (salaried, clean history), `rahul.mehta`, `meera.iyer`, `vikram.singh` (account-takeover scenario), `priya.nair` (scam scenario), `arjun.rao`. *Staff:* `ana.analyst` (fraud analyst), `sam.supervisor` (fraud supervisor), `dev.data` (data analyst), `carl.compliance` (compliance). Passwords and authenticator secrets: the owner's `dev-credentials.md`.

**A. Customer journey (Asha) — about 4 minutes**
1. Open https://barclaysaura.vercel.app → the Aurora sign-in page → username, password, then the 6-digit authenticator code. *Say:* there are no tokens in the browser; the session is a secure cookie.
2. **Home:** point at the balance card, "Needs your attention", spending insight, financial health score and recommendations with reasons.
3. **Assistant** (floating button): ask "What is my balance?" and "How much did I spend last month?". *Say:* it only reads her data and cannot move money.
4. **Transfer:** pick an own or internal payee, a small amount, go through review → OTP. **Open Mailpit (`localhost:8025`) in another tab, copy the 6-digit code from "Aurora Bank: Your one-time passcode", and enter it.** *Say:* the payment code is separate from the sign-in code. Watch the status go to **completed** (the page updates by live events and falls back to polling).
5. Open **Security centre** and show a "Was this you?" alert.

**B. Staff journey (fraud analyst) — about 2 minutes** (use a private window)
6. Sign in as `ana.analyst` → **Fraud monitoring**: KPIs, alerts over time, top reasons, model health.
7. **Alerts & cases:** open a case; show the reason codes, masked customer data and the timeline. *Say:* maker-checker means a supervisor must approve high-value closures.
8. **Rules & models:** show a rule's version history and the backtest and approval idea (optional if time allows).

**C. If asked to show fraud live:** the recorded fixtures for scenarios such as account takeover and the scam case can be replayed with the demo helpers (`make demo-ato`, `make demo-scam`) on the *local development stack*. These helpers **do not work in the Vercel-plus-tunnel layout**; on the hosted demo, show the alerts that already exist in the Ops queue instead.

**What to do if something fails:** wrong or expired OTP → start a new transfer and use the newest email; "assistant unavailable" → the hosted model's quota is spent, so the owner should switch back to the built-in assistant; site not loading → check the tunnel and the `demo-start.bat` window, or switch to the backup recording.

## 17. Likely questions and good answers

1. **Is this a real bank?** No. It is a simulation with synthetic data under a fictional brand. It is built to demonstrate how a real one could be engineered safely.
2. **How do you stop the same payment going through twice?** An idempotency key: repeats return the same result. Tested with 50 simultaneous identical requests → one transfer, one journal.
3. **How do you know the books balance?** Double-entry: every journal's debits equal credits, journals are insert-only, and a reconciliation job proves it and detects tampering in tests.
4. **How does the fraud engine decide?** Rules plus a LightGBM model produce a 0–1000 score; the band (allow / step-up / hold / block) decides what happens. The top reasons are shown in plain language.
5. **Why both rules and ML?** Rules are transparent and catch known patterns instantly; ML catches subtle combinations. The blend is `max(floor, 0.4×rules + 0.6×model)`.
6. **Is the model really that good?** On synthetic data it scores well, but a simple logistic regression does about as well, so it proves the pipeline, not real-world accuracy. We say so openly.
7. **What if the fraud engine goes down?** A fail-safe policy applies: small payments to established payees continue, medium ones need step-up, large ones are held. It never fails open on money. Tested by stopping the service.
8. **How is a bad rule change prevented?** Rules need a backtest and a different supervisor's approval; models run as a shadow challenger first.
9. **How do you protect customers' data?** Encryption at rest, masking, redaction before AI calls, consent-gated analytics, pseudonymous ids, an audit trail, and deny-by-default access control.
10. **Could the AI assistant move money or leak another customer's data?** No: it has no write tools, and the customer id comes from the session, not the model. A 20-attack prompt-injection suite had zero successes with the test model.
11. **Which AI model does it use?** It is model-agnostic. The demo default is a built-in deterministic model; we also tested Google Gemini through an OpenAI-compatible interface.
12. **Why a separate BFF?** It keeps tokens out of the browser, centralises session, CSRF and rate-limit protection, and exposes only an allow-listed set of routes.
13. **Why events and an outbox?** So that "money moved" and "tell the other services" can never get out of step.
14. **How do recommendations avoid mis-selling?** Eligibility and suitability rules run before any scoring; a product riskier than the customer's profile is never shown; every recommendation explains why.
15. **How scalable is it?** The services are stateless and can run as replicas; however, the 2-replica scaling test was not measured, and the load targets for risk scoring and transfer throughput were not met on the laptop used.
16. **What was the hardest part?** Good answers: the concurrency-safe ledger, reproducible fraud decisions, keeping the assistant grounded and read-only, and hosting the whole stack for free.
17. **Why is the live demo dependent on a laptop?** To host everything for free; a quick tunnel and Vercel connect the public site to the owner's Docker stack. A real deployment would use managed hosting.
18. **What would you do next?** Run the CI pipelines, re-test on server hardware, evaluate the assistant on a hosted model with proper quota, address the fairness flag, and add the stretch features (recurring transfers).
19. **Why use synthetic data?** Real customer data would be unsafe and unnecessary; the generator creates realistic personas and labelled fraud scenarios deterministically so results are reproducible.
20. **How did you verify it works?** About 950 automated tests, acceptance-criteria tracing, security scans, resilience drills, and an end-to-end check that signs in, pays with an OTP and asks the assistant through the live site.

## 18. Glossary (plain language)

- **Ledger / journal / entry:** the bank's accounting record; a journal is one event made of balanced debit and credit entries.
- **Idempotency:** doing the same request twice has the same effect as once.
- **Outbox pattern:** save an event with the data change in one transaction, publish it afterwards, so nothing is lost.
- **Redis Streams:** a fast message queue used for events.
- **BFF (backend for frontend):** a server built specifically for the web app, between the browser and the other services.
- **OIDC / Keycloak:** the standard sign-in protocol and the open-source server that implements it.
- **TOTP:** the 6-digit code from an authenticator app that changes every 30 seconds.
- **CSRF:** an attack where another website tricks your browser into sending a request; defended with a secret token.
- **OTP:** a one-time password, here emailed for payments and payee changes.
- **Cooling period:** a limit on how much can be sent to a newly added payee for 24 hours.
- **Name check:** comparing the name you type with the account holder's name (match / close match / no match).
- **STEP_UP:** asking the customer for extra proof when risk is medium.
- **Backtest:** replaying past decisions with a proposed new rule to see its effect before activating it.
- **Shadow / challenger / champion model:** the live model is the champion; a candidate runs silently alongside as the challenger.
- **SHAP:** a method that shows which inputs pushed the model's score up or down.
- **PSI / drift:** a measure of how much live data differs from the training data.
- **PR-AUC / recall / false-positive rate:** how well a fraud model finds fraud (recall) without raising too many false alarms.
- **Maker-checker:** one person proposes, another approves.
- **FOIR:** fixed-obligation-to-income ratio; the share of income already committed to loan payments.
- **EMI:** equated monthly instalment of a loan.
- **RAG / vector search:** retrieving relevant help articles by meaning to give the assistant facts to quote.
- **Prompt injection:** hiding instructions in data to trick an AI; the assistant treats data as non-instructional.
- **SSE:** a way for the server to push live updates to the browser.
- **Mailpit:** a local fake mailbox that catches emails the app "sends".

## 19. Fact sheet (numbers a script may quote)

| Item | Value |
|---|---|
| Phases | 10 (0–9), all coded and tested |
| Services | 4 (`bff`, `payments_core`, `risk_engine`, `intelligence`) plus workers |
| Customer pages / staff pages | 8 / 7 |
| Protected API routes tested by the access matrix | 83 |
| Seed data | 1,000 customers; about 228k transactions; about 30.9k transfers; 500 fraud transfers (about 1.7%) |
| Fraud bands | ALLOW 0–299, STEP_UP 300–599, HOLD 600–849, BLOCK 850–1000 |
| Fraud scoring budget | 150 ms timeout |
| Model result (synthetic test set) | PR-AUC 0.98; recall 1.00 at 2% false-positive rate |
| Segments | 5 (silhouette 0.33) |
| Recommendation quality | precision@3 0.1325 vs popularity baseline 0.1129 |
| OTP | 6 digits, 5-minute expiry, 3 attempts |
| Transfer limits | ₹2,00,000 per transaction; ₹5,00,000 per day; ₹50,000 to a new payee in 24 h |
| External transfer reversal | within 60 s of rejection or 30 s timeout |
| "Not me" freeze | within 5 s |
| Assistant | 8 read-only tools; 18 knowledge articles; 50-question golden set; 20 attack prompts |
| Session | 15-minute idle, 8-hour absolute |
| Hosted demo address | https://barclaysaura.vercel.app (live only while the owner's laptop is running the demo) |

---
*Source documents in the repository for deeper detail: `docs/SPEC.md` (full specification), `docs/PROGRESS.md` (phase-by-phase results), `docs/architecture/` (HLD, LLD, events, state machines), `docs/testing/` (traceability, performance, assistant and recommendation evaluations), `ml/fraud/model_card.md`, `docs/security/`, `docs/ops/demo-checklist.md`, and the architecture decision records in `docs/adr/`.*
