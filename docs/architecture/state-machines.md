# State machines

Transfer and alert diagrams are generated from the transition tables the domain enforces (`tools/state_diagrams.py`); a transition not drawn here raises `IllegalStateTransition` / `Conflict`.

## Transfer (`payments_core.domain.transfers.model.TRANSITIONS`)

```mermaid
stateDiagram-v2
  [*] --> INITIATED
  INITIATED --> CANCELLED
  INITIATED --> RISK_SCORED
  RISK_SCORED --> AWAITING_AUTH
  RISK_SCORED --> BLOCKED
  RISK_SCORED --> CANCELLED
  AWAITING_AUTH --> AUTHORISED
  AWAITING_AUTH --> BLOCKED
  AWAITING_AUTH --> CANCELLED
  AUTHORISED --> BLOCKED
  AUTHORISED --> FUNDS_RESERVED
  AUTHORISED --> HELD
  AUTHORISED --> POSTED
  HELD --> CANCELLED
  HELD --> FUNDS_RESERVED
  HELD --> POSTED
  HELD --> REVERSED
  FUNDS_RESERVED --> REVERSED
  FUNDS_RESERVED --> SENT_TO_NETWORK
  SENT_TO_NETWORK --> POSTED
  SENT_TO_NETWORK --> REVERSED
  POSTED --> COMPLETED
  BLOCKED --> [*]
  CANCELLED --> [*]
  COMPLETED --> [*]
  REVERSED --> [*]
```

Rules beyond the table:
- **OWN and INTERNAL transfers never use the network.** They go AUTHORISED (or HELD) → POSTED → COMPLETED.
- **EXTERNAL transfers must reserve funds.** They go FUNDS_RESERVED → SENT_TO_NETWORK. The receiving bank's callback leads to POSTED → COMPLETED, or REVERSED when it rejects. With no answer within 30 s, the platform asks for the status, then reverses.
- **HELD** is the fraud-review state. RELEASE_PAYMENT continues the transfer; REJECT_PAYMENT returns the funds.

## Fraud alert (`ALERT_TRANSITIONS`)

```mermaid
stateDiagram-v2
  [*] --> NEW
  NEW --> ASSIGNED
  NEW --> AUTO_CLOSED
  NEW --> RESOLVED
  ASSIGNED --> AUTO_CLOSED
  ASSIGNED --> IN_REVIEW
  ASSIGNED --> RESOLVED
  IN_REVIEW --> ASSIGNED
  IN_REVIEW --> AUTO_CLOSED
  IN_REVIEW --> RESOLVED
  AUTO_CLOSED --> [*]
  RESOLVED --> [*]
```

## Fraud case

A case gathers a customer's alerts. Closing a case with more than ₹1,00,000 at risk goes to PENDING_APPROVAL, and a *different* supervisor must approve it (maker-checker, UC10-AC4).

```mermaid
stateDiagram-v2
  [*] --> OPEN
  OPEN --> CLOSED
  OPEN --> INVESTIGATING
  OPEN --> PENDING_APPROVAL
  INVESTIGATING --> CLOSED
  INVESTIGATING --> PENDING_APPROVAL
  PENDING_APPROVAL --> CLOSED
  PENDING_APPROVAL --> INVESTIGATING
  CLOSED --> [*]
```
