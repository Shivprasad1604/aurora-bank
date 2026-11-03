# Recommendation engine

Code: `services/intelligence/src/intelligence/domain/recommend.py` (pure), orchestration in `application/service.py`, offline evaluation in `ml/recommendations/evaluate.py`.

## Pipeline

```
all ACTIVE products
  → not already held
  → not dismissed in the last 30 days
  → eligibility   (age, minimum income, regular income, loans: max principal by FOIR ≥ product minimum)
  → suitability   (product risk level ≤ customer's risk level; no risk profile → level 1 only)
  → no loans while a fraud case is open
  → weighted score + reasons (1–3; must quote ≥ 1 real value, else the product is dropped)
  → sort by score, then product id
  → business rules: max 1 loan; max 2 per family
  → top 5
```

Without `PERSONALISATION` consent the customer gets a fixed list of popular, capital-protected products, labelled "Not personalised". Nothing about the customer is read, and nothing is stored.

## Scoring formula

`score = Σ weight[family][component] × component`, with every component in 0–1.

| Component | Definition |
|---|---|
| segment_affinity | Learned share of the customer's segment that holds or applied for **this product**, scaled by the segment's best product (ADR 0009). Falls back to a static segment × family table when no segments exist yet. |
| page_interest | min(product page views in 30 days ÷ 5, 1) |
| income_regularity (LOAN, INSURANCE) | 1 − σ/μ of monthly income over 3 months |
| affordability (LOAN) | min(max eligible principal at 50/55% FOIR ÷ product maximum, 1) |
| surplus (INVESTMENT) | min(investable surplus ÷ ₹3 lakh, 1) |
| savings_rate (INVESTMENT) | min(savings rate ÷ 30%, 1) |
| idle_balance (SAVINGS) | min(idle balance ÷ ₹2 lakh, 1) |
| dependants_proxy (INSURANCE) | 1 if salaried or self-employed, else 0.4 |

The weights are `with_affinity_weight(AFFINITY_WEIGHT)`. `segment_affinity` gets `AFFINITY_WEIGHT = 0.75`, and the family's other `BASE_WEIGHTS` are rescaled to share the remaining 0.25. The value was chosen offline on the train half (`docs/testing/reco-eval.md`).

## Reasons

Each reason comes from a template filled with the customer's real values, in Indian notation (₹ lakh/crore):

- "Your income of about ₹1.2 lakh a month has been regular for the last 3 months."
- "You could borrow up to ₹8.4 lakh within safe EMI limits."
- "You could invest about ₹2.1 lakh after keeping a 3-month emergency buffer."
- "About ₹1.2 lakh has sat idle in your savings for 3 months."
- "You looked at this product 3 times recently."

## Refresh and caching

- **Nightly** (01:30 IST, `intelligence.workers jobs`): profiles for all customers → segmentation → affinity relearned → recommendations for every customer with `PERSONALISATION` consent. Results are stored in `intel.recommendations` with a 7-day expiry.
- **Event-driven:** a salary credit, a movement ≥ ₹1 lakh, a fraud case opened or closed, or a risk-profile update marks the customer dirty in Redis (`intel:dirty`). The jobs worker recomputes dirty customers every 30 s. A dismissal recomputes immediately.
- **Serving:** `GET /v1/recommendations` reads Redis (`intel:reco:<customer>`), then the stored rows, then computes on a miss. Withdrawing `PERSONALISATION` deletes stored rows and the cache entry.

## Loans and investments

- EMI = P·r·(1+r)^n / ((1+r)^n − 1), r = annual rate ÷ 12 ÷ 100. Computed in `Decimal` (40 digits) and rounded HALF_EVEN to the paisa. 15 reference cases are checked against exact rational arithmetic (UC12-AC4).
- FOIR = (existing EMIs + new EMI) ÷ monthly income. The limit is 50%, or 55% above ₹1,00,000 a month.
- Amortisation rounds interest HALF_EVEN each month. Principal per row is clamped, and the last instalment clears the remainder, so the balance ends at exactly zero.
- Risk profile: 8 questions, each answer worth 1–5 points, giving a score of 8–40. Bands: Conservative ≤ 14, Moderately conservative ≤ 20, Moderate ≤ 27, Moderately aggressive ≤ 33, Aggressive ≤ 40. Each band maps to a maximum product risk of 1–5 and to allocation bands. A disclaimer is always shown.

## Evaluation

`make eval-reco` writes `docs/testing/reco-eval.md`: precision@3, recall@5 and coverage against a popularity baseline on a 50/50 customer split, using the generator's adoption labels.
