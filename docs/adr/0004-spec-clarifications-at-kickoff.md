# ADR 0004 — Spec clarifications made at kickoff

- **Status:** Accepted (human instructed to proceed with the proposed resolutions)
- **Date:** 2026-11-03

| # | Spec issue | Decision |
|---|---|---|
| 1 | UC09-AC3 cites "fail-safe policy (14.5)", but the policy is in Section 13.5 | Section 13.5 is authoritative |
| 2 | `categories.yaml` appears under `data/products/` (Section 9) and as `data/categories.yaml` (Section 14) | `data/categories.yaml` |
| 3 | External fee is "₹2.50 + GST under ₹10,000, ₹5 + GST above"; exactly ₹10,000 is unspecified | `< ₹10,000` → ₹2.50; `≥ ₹10,000` → ₹5; GST 18% HALF_EVEN on the fee |
| 4 | OTP appears only after the STEP_UP questionnaire in the flow, but every transfer passes `AWAITING_AUTH` | OTP is required for every INTERNAL and EXTERNAL transfer (in line with the RBI 2025 two-factor directions). OWN-account transfers authorise without an OTP. The questionnaire appears only on STEP_UP. |
| 5 | The fail-safe policy references payee age; OWN transfers have no payee | OWN transfers → ALLOW under the fail-safe (funds stay with the customer) |
| 6 | Seed rules skip R005 | Ids kept as specified; R005 left unused |
| 7 | Fraud fixture 8 ("subtle") triggers no seed rule | `rules_band` ALLOW (Phase 3) with a `NEW_DEVICE` signal reason; full-engine expectation STEP_UP (Phase 4, ML) |
| 8 | Audit events are written by a single consumer of `audit.events` | Audit is eventually consistent (sub-second). Tests assert eventual presence. Money-critical writes still emit the audit event through the same outbox transaction, so it cannot be lost. |
| 9 | Phase 3 scoring before an ML model exists | With no champion loaded, `score = max(floor, rule_score)` and `model_version = null`. The 0.4/0.6 blend applies once a champion is deployed. |
