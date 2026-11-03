# ADR 0009 — Intelligence: customer identity, learned segment affinity, latency measurement

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

The spec is silent on three points that Phase 6 has to settle.

1. **Identity.** Requests reach intelligence with the caller's Keycloak `sub`. payments_core maps `sub` to a customer in its own schema, but intelligence must not read another service's schema. It also should not make a synchronous call to payments_core on every request.
2. **Segment affinity.** SPEC 15 names "segment affinity" as a scoring input but does not say how it is derived. The first version used a hand-written segment × family table. In the offline evaluation (UC12-AC3) it lost to the popularity baseline: precision@3 0.088 against 0.113.
3. **Latency evidence.** UC11-AC5 asks for collection at 200 events/s with p95 < 100 ms. Measured from the Windows host through Docker Desktop's port forwarding, a single empty database transaction already costs about 21 ms, and the forwarder serialises concurrent connections. A host-side test therefore measures the forwarder, not the service. ADR 0006 hit the same problem for risk scoring.

## Decision

1. `intel.customer_attributes` stores `auth_sub`, the Keycloak subject. The intel seed and the future customer-onboarding flow fill it, the same way `payments.customers_ref.keycloak_sub` is filled. Each process caches the `sub → (customer_id, subject_id)` mapping. A login with no mapping gets 403, matching payments_core. Analytics data is keyed by `subject_id = HMAC(customer_id)`, never by the login subject.
2. Segment affinity is **learned per product**: the share of a segment's customers who hold a product or applied for it (`customer_products` ∪ APPLY feedback), scaled by the segment's best product. It is recomputed after each nightly segmentation. The weight of `segment_affinity` (`AFFINITY_WEIGHT = 0.75`; the other components are rescaled) was chosen on the *train* half of a 50/50 split, and the test half is reported in `docs/testing/reco-eval.md`. If no affinity is available (no segments yet), the static family table is used.
3. Latency ACs (UC11-AC5, UC12-AC6) are asserted **inside the compose network**, by `tests/live/test_intel_live.py` through the real BFF → intelligence path. In-process tests cover correctness under the same burst: 200 concurrent requests, all accepted, none lost.

## Consequences

- No cross-schema reads and no per-request call to payments_core. A customer created outside the seed needs a matching `customer_attributes` row; that onboarding event is future work (out of scope for the simulated bank).
- Holdout precision@3 is 0.1325 against the 0.1129 baseline. Recall@5 is lower (0.38 against 0.41) because eligibility and suitability rules block some popular products; that trade-off is intended.
- Live numbers (2026-11-03): collection p95 73 ms at 200 events/s; recommendations p95 65 ms at 20 req/s.
