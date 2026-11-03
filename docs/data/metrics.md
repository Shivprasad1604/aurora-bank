# Metric definitions (staff analytics)

All metrics are computed by the intelligence service from `intel.*` tables and views. Times are stored in UTC. Day and month boundaries are taken in **IST** (`AT TIME ZONE 'Asia/Kolkata'`). Money is in paise (integer `bigint`), formatted as ₹ only in the UI. Every number shown on a dashboard has a matching SQL reference query in `services/intelligence/tests/integration/test_analytics.py` (UC11-AC4).

Clickstream contains only customers who consented to `ANALYTICS`, keyed by a pseudonymous `subject_id`. Engagement metrics therefore describe the consenting population.

| Metric | Definition | Source |
|---|---|---|
| DAU / WAU / MAU | Distinct `subject_id` with ≥ 1 event in the last 1 / 7 / 30 days (rolling, up to "now"). | `clickstream_events` |
| Daily active users, sessions, page views | Per IST day: distinct subjects, distinct `session_id`, count of `page_view`. | `v_daily_engagement` |
| Sessions per user (30 d) | Sessions ÷ distinct subjects, over the last 30 days. | `clickstream_events` |
| Average session duration (30 d) | Mean over sessions of (last event − first event), in seconds. A one-event session counts as 0 s. | `clickstream_events` |
| Feature adoption (30 d) | Distinct subjects with a `page_view` under `/app/<feature>`, per feature. | `clickstream_events` |
| Transfer funnel | **initiated** = transfers created; **authorised** = reached AUTHORISED or later; **completed** = final status COMPLETED; **dropped** = CANCELLED, BLOCKED or REVERSED. Drop-off = 1 − next stage ÷ previous stage. | `v_transfer_funnel` (from `payments.transfers` events) |
| Spend by segment × category × month | Sum of debits excluding categories Transfers and Investments, grouped by the customer's current segment (UNSEGMENTED if none), category and IST month; plus the number of distinct customers. | `v_spend_by_segment_category_month` |
| Income vs spend | Per IST month: credits excluding Transfers and Refunds; debits excluding Transfers and Investments. | `txn_facts` |
| Product affinity (adoption, lift) | adoption_rate = customers in segment S holding product P ÷ customers in S. lift = adoption_rate ÷ (holders of P ÷ all profiled customers). Lift > 1 means S holds P more than average. | `v_product_affinity` |
| Recommendation CTR | CLICK ÷ IMPRESSION events, per product and per day. | `v_reco_performance_daily`, `recommendation_feedback` |
| Recommendation conversion | APPLY ÷ IMPRESSION. | same |
| Financial health score (per customer) | 0–100 = 40 × min(savings rate ÷ 20%, 1) + 30 × (1 − min(spend CV, 1)) + 30 × min(buffer months ÷ 6, 1). Savings rate = (median monthly income − average monthly spend) ÷ income over the last 3 months. Spend CV = coefficient of variation of monthly spend. Buffer months = current balance ÷ average monthly spend. | `behaviour_profiles` |
| Assistant usage and satisfaction | Conversations started per IST day; turns = assistant messages; question category = first tool used (or refusal / general); tool usage = tool calls per tool; latency p50/p95 of full answers (ms); guardrail triggers = count per flag (pii_redacted_input, injection_blocked, money_movement, grounding_retry, grounding_fallback, pii_redacted_output, system_prompt_leak, tool_budget_exhausted); thumbs-up rate = UP ÷ (UP + DOWN) over rated answers. | `assistant.conversations`, `assistant.messages`, `assistant.feedback` |

## Segments

KMeans on standardised features (recency, frequency, monetary, savings rate, engagement, lifestyle share, essentials share, health share, investment share), seed 42, with k from 4–6 chosen by silhouette. Names come from centroid rules (`intelligence/domain/segments.py`). See `docs/data/segments.md` for the current run.
