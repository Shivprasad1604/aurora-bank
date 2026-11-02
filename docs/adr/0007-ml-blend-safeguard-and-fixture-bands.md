# ADR 0007 — The model may raise risk, never lower what the rules require

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

SPEC 13.2 combines rules and ML as `score = max(floor(floor_band), round(0.4·rule + 0.6·ml))`. With the first trained champion, two fraud fixtures (S4 rapid-fire, S5 slow-burn) fell from **STEP_UP under rules alone** to **ALLOW under the full engine**. A low ML score diluted the fired rules: 0.4 × 300 = 120. A bank should not let a statistical model silently remove a control that an explicit, governed rule asked for.

The full-engine bands in the fixtures were placeholders chosen at kickoff, before any model existed (ADR 0004 #7). With a model, S2 (safe-account scam with NO_MATCH, 9× amount and questionnaire "yes") scores BLOCK, and S6 (6× amount from a new city at 02:10) scores HOLD. Both are stricter than the placeholders and defensible for those scenarios.

## Decision

1. Keep the SPEC blend exactly, and add one safeguard:
   `score = max(floor_score, round(0.4·rule + 0.6·ml), min(rule_score, 599))`.
   Rules alone can still require STEP_UP or HOLD, but cannot BLOCK unless the model (or a hard floor) agrees. Without a deployed model, `score = max(floor, rule_score)` as before.
2. Revise the full-engine expectations for S2 (HOLD → **BLOCK**) and S6 (STEP_UP → **HOLD**), with the rationale recorded in `data/generator/src/pbip_generator/fixtures.py`. The rules-only expectations are unchanged.
3. The UC09-AC1 test also asserts that the full-engine band is **never weaker than the rules-only band** for every fixture.

## Consequences

- This deviates slightly from the literal SPEC formula. It is flagged to the product owner for confirmation.
- The ML component still drives escalation (S8 "subtle new device": rules ALLOW → engine STEP_UP).
- Model quality caveat (model card): on synthetic data the champion reaches recall 1.0 at FPR ≤ 2% (PR-AUC 0.988). The test month has only 50 fraud cases, and these numbers are optimistic compared with real fraud.
