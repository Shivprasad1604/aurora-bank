# ADR 0018 — Recommendations: eligibility first, then a weighted score with segment affinity

- **Status:** Accepted (refines ADR 0009)
- **Date:** 2026-11-03

## Context
Recommendations for loans and investments are regulated-adjacent: a customer must never be shown a product they are not eligible for or that is unsuitable for their risk profile, and each suggestion needs a reason a customer can read.

## Decision
1. **Hard filters first** (property-tested, never violated): loan eligibility (FOIR limit, income, tenure), investment suitability (product risk ≤ the customer's `max_product_risk`, a valid risk profile), and not already held.
2. **Then rank** the remaining candidates with a weighted score per product family, from components such as income regularity and affordability (loans), surplus and savings rate (investments), idle balance (savings), page interest, and a learned **segment affinity**.
   - Affinity is the product's adoption rate in the customer's segment, scaled to 0–1 by that segment's most-held product.
   - It carries weight **0.75**, and the other components are rescaled so each family still sums to 1.
3. **Every item carries reasons** (for example "You could borrow up to ₹X within safe EMI limits") and the page shows them.
4. **Consent:** without PERSONALISATION consent the customer sees a non-personalised list, labelled as such.
5. **Evaluation:** offline precision@3 against the popularity baseline (`make eval-reco`); online CTR and conversion on the staff dashboard.

## Consequences
- Affinity needs holdings data; with none, the ranking falls back to the other components.
- The weight (0.75) was set by evaluation against the baseline (ADR 0009, `docs/testing/reco-eval.md`, UC12-AC3) and is the constant `AFFINITY_WEIGHT` in `domain/recommend.py`.
