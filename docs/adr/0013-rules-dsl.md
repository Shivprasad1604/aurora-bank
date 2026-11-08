# ADR 0013 — Fraud rules as a JSON DSL, not code

- **Status:** Accepted
- **Date:** 2026-11-03

## Context
Analysts must be able to add and change rules quickly, without a deployment, and a bank needs every rule change reviewed, tested and reversible. Evaluating user-supplied expressions with `eval` or a general scripting language is unsafe.

## Decision
Rules are a JSON condition tree: `all` / `any` / `not` nodes over leaves `{feature, op, value}`.
- **Validation:** a Pydantic schema accepts only known features and operators, and rejects everything else when the rule is drafted.
- **Evaluation:** a small interpreter in `risk_engine/domain/rules.py`. There is no `eval` or code execution, so a rule cannot do more than compare features.
- **Lifecycle:** DRAFT → backtest on labelled history (precision, recall, alert volume) → PENDING_APPROVAL → ACTIVE, with **maker ≠ checker**. Rules are versioned and never edited in place.
- **Rulesets:** an immutable set of rules; activation creates a new version and keeps the previous one, so **rollback is one approval**.
- **Explainability:** a fired rule yields its customer-readable reason text. Rules can carry a hard floor band (for example, a rule can require at least STEP_UP).
- **Features:** the same `pbip_features` code serves rules, the model and the backtest, so a backtest predicts live behaviour.

## Consequences
- The vocabulary is limited to the features the engine computes; new features need code.
- Rules cannot loop or call out, which is the point.
- Every activation and rollback is in the audit trail and can be reproduced from the stored rule versions.
