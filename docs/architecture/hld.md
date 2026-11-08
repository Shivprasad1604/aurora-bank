# High-level design

PBIP is the fictional "Aurora Bank" platform. This document gives the C4 context and container views, then the key sequences.

Related documents:
- Decisions: the [ADRs](../adr/).
- State machines: [state-machines.md](state-machines.md).
- Events: [event-catalogue.md](event-catalogue.md).
- APIs: [`contracts/openapi`](../../contracts/openapi/).

## C4 — System context

```mermaid
flowchart TB
  cust(["Customer<br/>(web, MFA)"])
  staff(["Bank staff<br/>analyst · supervisor · data · compliance"])
  pbip["PBIP / Aurora Bank<br/>payments, fraud prevention, intelligence, assistant"]
  net["Payment network (mock)<br/>external bank transfers"]
  llm["LLM provider<br/>(redacted prompts only)"]
  mail["Email / SMS gateway<br/>(Mailpit in dev)"]
  cust -- "banking, payments, assistant" --> pbip
  staff -- "fraud ops, analytics, governance" --> pbip
  pbip -- "submit transfer / status" --> net
  net -- "signed settlement callback" --> pbip
  pbip -- "assistant turns" --> llm
  pbip -- "OTPs, alerts" --> mail
```

## C4 — Containers

```mermaid
flowchart LR
  subgraph edge[Edge]
    web["web edge<br/>nginx :8000 locally, Vercel when hosted<br/>static SPA + CSP + /api, /auth proxy"]
    kc["Keycloak<br/>OIDC, TOTP"]
  end
  subgraph app[Application]
    bff["BFF (FastAPI)<br/>sessions, CSRF, allow-list,<br/>rate limits, SSE proxy"]
    pc["payments_core (modular monolith)<br/>accounts · ledger · payees · transfers ·<br/>auth challenges · notifications · fraud ops ·<br/>audit · reconciliation · mock network"]
    re["risk_engine<br/>online features · rules DSL · LightGBM +<br/>calibration · shadow challenger · governance · drift"]
    ie["intelligence<br/>consent · collector · analytics views · profiles ·<br/>segments · recommendations · loans · assistant"]
    w1["payments-worker<br/>outbox relay, consumers,<br/>scheduler, network sender"]
    w2["risk-worker<br/>feature consumers, async scoring, drift"]
    w3["intel-worker<br/>facts, profiles, recommendations"]
  end
  subgraph data[Data]
    pg[("Postgres 16 + pgvector<br/>schema per service")]
    rd[("Redis 7<br/>streams · sessions · features · limits")]
    ml[("MLflow<br/>model registry")]
  end
  web --> bff
  bff --> pc & re & ie
  pc -- "HTTP 150 ms + breaker" --> re
  ie -- "customer-scoped HTTP" --> pc
  pc & re & ie --> pg
  w1 & w2 & w3 --> pg
  pc & re & ie & w1 & w2 & w3 --> rd
  re --> ml
```

**Rules that shape the design (CLAUDE.md):**
- **Layering:** `api → application → domain ← infrastructure`; the domain is pure Python. payments_core modules talk only through each module's `service.py`. Import-linter enforces both.
- **Money:** integer minor units only.
- **Ledger:** balances change only through `LedgerService.post` / `HoldService`.
- **Events:** emitted only via the outbox.
- **Assistant:** read-only.

## Key sequences

### Create and confirm a transfer

```mermaid
sequenceDiagram
  autonumber
  participant B as Browser
  participant F as BFF
  participant P as payments_core
  participant R as risk_engine
  participant DB as Postgres
  B->>F: POST /api/transfers (Idempotency-Key, CSRF)
  F->>P: POST /v1/transfers (user token)
  P->>DB: idempotency record, transfer INITIATED
  P->>R: POST /v1/score (≤150 ms; breaker)
  alt engine answers
    R-->>P: band + reasons (assessment stored)
  else timeout / open breaker
    P->>P: fail-safe policy (never fails open)
  end
  P->>DB: RISK_SCORED → AWAITING_AUTH, OTP challenge bound to amount + payee; outbox
  P-->>B: 201 {next_action: QUESTIONNAIRE | OTP}
  B->>F: POST /api/transfers/{id}/confirm {otp}
  F->>P: confirm
  P->>DB: one transaction — AUTHORISED; HELD, or a hold + post via LedgerService (balanced journal); outbox events
  P-->>B: status (live updates over SSE from TransferStatusChanged)
```

### External payment with reversal

```mermaid
sequenceDiagram
  participant P as payments_core
  participant W as payments-worker
  participant N as mock network
  P->>P: AUTHORISED → FUNDS_RESERVED (hold), outbox SendExternalPayment
  W->>N: submit (originator ref, callback URL)
  P->>P: SENT_TO_NETWORK
  alt network rejects
    N->>P: HMAC-signed callback REJECTED
    P->>P: release the hold → REVERSED; notify the customer
  else no answer within 30 s
    W->>N: status enquiry
    W->>P: REVERSED (NETWORK_TIMEOUT) unless SETTLED
  else settles
    N->>P: callback SETTLED → post journal → POSTED → COMPLETED
  end
```

### Risk scoring

```mermaid
sequenceDiagram
  participant P as payments_core
  participant R as risk_engine
  participant RS as Redis (online features)
  participant DB as risk schema
  P->>R: score(subject, customer, amount, payee, device, city)
  R->>RS: velocity, device, payee-age and balance features (shared pbip_features)
  R->>R: rules DSL (active ruleset, cached 10 s) + LightGBM champion (calibrated)
  R->>R: challenger in shadow (stored only, never decides)
  R->>DB: assessment + feature snapshot + model and ruleset versions (reproducible)
  R-->>P: band ALLOW | STEP_UP | HOLD | BLOCK, score, SHAP reasons
  R->>DB: outbox RiskAssessed
```

### Fraud alert and customer response

```mermaid
sequenceDiagram
  participant W as payments-worker (alert raiser)
  participant C as Customer
  participant A as Analyst
  W->>W: RiskAssessed (HOLD/BLOCK) or TransferStatusChanged → FraudAlertRaised, case opened, SLA timers
  C->>C: Security centre: "Was this you?"
  alt "No, this wasn't me"
    C->>W: NOT_ME → outgoing payments frozen (< 5 s), priority raised
  else "Yes, it was me"
    C->>W: CONFIRMED → held payment auto-released if risk score < 750, otherwise recorded for the analyst
  end
  A->>A: assign → case view (reasons, SHAP, timeline) → actions (release / reject / block payee / freeze)
  A->>A: reimbursement, and closing a high-value case, need a supervisor (maker ≠ checker)
```

### Assistant turn

```mermaid
sequenceDiagram
  participant B as Browser
  participant I as intelligence
  participant L as LLM provider
  participant T as read-only tools
  B->>I: message (≤ 2,000 chars) via BFF (session, CSRF, rate limits)
  I->>I: redact PII, injection heuristics
  loop ≤ 4 tool calls, 20 s budget
    I->>L: system prompt v1 + redacted history
    L-->>I: tool call
    I->>T: call with the *session's* customer token (no ids from the model)
  end
  L-->>I: answer draft
  I->>I: grounding (every number in tool results) · PII leak check · disclaimers
  I-->>B: SSE text_delta… done (with KB citations); stored redacted
```

### Recommendation generation
See [recommendations.md](recommendations.md). In short:
1. Profiles and segments come from consented behaviour.
2. Candidates are filtered by eligibility and suitability, so they can never violate the rules.
3. Candidates are scored by affinity × segment lift, and served with a reason and a TTL.
4. Feedback events feed the CTR and conversion evaluation.
