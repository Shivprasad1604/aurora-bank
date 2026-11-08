# ADR 0012 — LightGBM with isotonic calibration for fraud scoring

- **Status:** Accepted
- **Date:** 2026-11-03

## Context
The fraud model must score in single-digit milliseconds on a CPU, run beside an explicit rules engine, and give a defensible reason for every decision. Scores feed a 0–1000 scale and thresholds, so they must behave like probabilities.

## Decision
- **Model:** gradient-boosted trees (LightGBM, `num_leaves = 31`) on the shared online features.
  - They handle mixed numeric and categorical features and need no scaling.
  - They score in about 2 ms.
  - TreeSHAP gives exact per-decision contributions, which become the reason codes and the SHAP chart in the case view.
- **Calibration:** isotonic regression, fitted on the **validation month**, never on the test month. A raw boosted-tree score is not a probability, and thresholds and alert-rate planning need one.
- **Split:** time-based (earlier months train, then validation, then test), so nothing from the future leaks into training.
- **Gates (UC09-AC5):** recall ≥ 0.80 at FPR ≤ 2% on the held-out test set.
  - Training fails and registers nothing if the gate is missed.
  - CI uses a relaxed gate (0.40) on the small dataset only.
- **Registry:** MLflow `fraud-lgbm`, with params, metrics, the calibrator, the feature list, SHAP summary, a data hash and the git commit.
- **Blend:** see ADR 0007: the model may raise a decision but cannot lower what the rules require.

## Consequences
- Training data is synthetic, so the reported metrics (recall 1.0 at FPR ≤ 2%, PR-AUC 0.988 on 50 test fraud cases) are optimistic. The model card says so.
- Isotonic calibration can overfit a small validation set. The fairness check, baselines and drift monitoring (PSI) catch regressions.
- Replacing the model is a registry promotion, not a code change (ADR 0014).
