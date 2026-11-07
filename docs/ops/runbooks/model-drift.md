# FeatureDrift

**Fires when** the nightly drift job finds a population stability index (PSI) above 0.2 for any of the top-10 model features, or for the score distribution, against the training baseline.

**Impact:** the fraud model may be miscalibrated, which shows up as more false positives (customer friction) or more misses. The rules still apply.

## Diagnose
1. **Risk engine** dashboard → "Feature drift". Which features drifted? Is the drift seasonal (salary days, festivals) or new behaviour?
2. Ops → Rules & models → drift report. Compare the alert rate by band with last week.

## Act
1. Retrain: `make train-fraud`. Training enforces the gates (recall ≥ 0.80 at FPR ≤ 2%) and registers a candidate.
2. Deploy the candidate as the **shadow challenger**. It never affects decisions.
3. Compare champion and challenger on live traffic, then promote. Promotion needs maker-checker approval.
4. Short term, an analyst may draft a rule to cover a newly exploited pattern (draft → backtest → supervisor approval).
