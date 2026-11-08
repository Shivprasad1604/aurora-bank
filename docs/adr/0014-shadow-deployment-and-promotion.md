# ADR 0014 — Shadow challenger and maker-checker model promotion

- **Status:** Accepted
- **Date:** 2026-11-03

## Context
A new fraud model should be proven on live traffic before it affects customers, and promotion of a model that blocks payments must not be a single person's decision.

## Decision
- A **challenger** model is deployed in *shadow*: it is scored on every request and the score is **stored only**. It never changes a decision (UC09-AC7, tested).
- **Promotion** is allowed only after at least 1,000 shadow scores (`MIN_SHADOW_SCORES`). The comparison report shows PR-AUC on labelled cases, alert rate and p99 latency for champion and challenger.
- Promotion is a **maker-checker** approval: the requester cannot approve their own request.
- Models hot-reload in every engine process within about 15 s, so a promotion needs no restart.
- **Rollback** is a promotion of the previous champion, with the same approval.

## Consequences
- Shadow scoring adds a few milliseconds per request.
- Labels arrive only when cases close, so the PR-AUC comparison improves with time. The alert-rate comparison is available immediately.
