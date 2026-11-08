# Model card — fraud-lgbm

- **Version:** fraud-lgbm-v1
- **Data hash:** `424d15b179082721` · **Git commit:** `08528f1`
- **Model:** LightGBM binary classifier with `scale_pos_weight`, early stopping on validation PR-AUC, isotonic calibration on the validation month.
- **Intended use:** real-time scoring of outgoing payee transfers at Aurora Bank (simulated). Blended with rules: `max(floor, round(0.4·rule + 0.6·ml))`.
- **Training data:** synthetic only (SPEC 19). Time-based split: months 1–4 train, month 5 validation, month 6 test.
- **Rows:** train 18931 (352 fraud) · validation 5532 (88) · test 5332 (60)

## Test-set metrics

| Metric | Value |
|---|---|
| pr_auc | 0.9796 |
| roc_auc | 0.9999 |
| recall_at_fpr_1pct | 1.0000 |
| recall_at_fpr_2pct | 1.0000 |
| fpr_at_2pct_threshold | 0.0051 |
| value_weighted_recall_at_fpr_2pct | 1.0000 |
| precision_at_operating_threshold | 0.6897 |
| recall_at_operating_threshold | 1.0000 |
| fpr_at_operating_threshold | 0.0051 |
| operating_threshold | 0.0882 |
| positives | 60.0000 |
| rows | 5332.0000 |
| valid_pr_auc | 0.9783 |
| best_iteration | 56.0000 |
| predict_latency_p99_ms | 0.1352 |

**Gate (UC09-AC5):** recall at FPR ≤ 2% ≥ 0.80 → **PASSED**

## Baselines (test set)

| Model | PR-AUC | Recall @ FPR 2% |
|---|---|---|
| **fraud-lgbm** | 0.980 | 1.000 |
| rules_only | 0.782 | 0.750 |
| logistic_regression | 0.983 | 1.000 |
| isolation_forest | 0.583 | 0.683 |

## Operating threshold

Chosen on validation by minimising `50 × missed fraud + 1 × false alert`: p ≥ 0.088 (ml_score ≥ 88). Band boundaries (300/600/850) apply to the blended score.

## Fairness (FPR by persona at the operating threshold)

| Persona | FPR |
|---|---|
| family | 0.0071 |
| high_earner | 0.0043 |
| retiree | 0.0027 |
| student | 0.0025 |
| trader | 0.0066 |
| young_pro | 0.0046 |

Max/min ratio 2.89 → **FLAGGED** (> 1.5): review before promotion.

## Top features (gain)

- `payee_age_hours`
- `hour_of_day_deviation`
- `transfer_type=INTERNAL`
- `is_first_transfer_to_payee`
- `new_device_24h`
- `amount_to_p95_90d_ratio`
- `amount_to_balance_ratio`
- `payee_reputation_reports`
- `balance_drain_ratio_60m`
- `customer_tenure_days`

## Limitations

- Trained on synthetic scenarios; real fraud patterns differ and drift.
- 'Subtle' fraud (new device only, normal amount) is the hardest class.
- Reason codes use LightGBM TreeSHAP contributions mapped to plain language.
