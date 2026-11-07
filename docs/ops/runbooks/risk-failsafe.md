# RiskFailsafeHigh

**Fires when** more than 1% of risk decisions over 5 minutes come from the **fail-safe policy** instead of the risk engine (`risk_failsafe_decisions_total`).

**Impact:** payments are not scored by the model. The fail-safe policy (SPEC 13.5) never fails open:
- payee age > 30 days and amount ≤ ₹10,000 → ALLOW, with asynchronous scoring later;
- amount ≤ ₹1,00,000 → STEP_UP;
- above that → HOLD.

Customers see more step-ups and holds, and analysts see more held payments.

## Diagnose
1. Grafana → **Risk engine**: is the circuit breaker open (`risk_circuit_open` = 1)? Is p99 scoring latency above 150 ms?
2. `docker compose ps risk-engine`, then `docker compose logs risk-engine --since 15m`.
3. `/health/ready` on :8002 checks the database, Redis and the loaded model.

## Act
- **Engine down:** `docker compose up -d risk-engine`. The breaker half-opens after 15 s and closes on success.
- **Engine slow:** scale it with `docker compose up -d --scale risk-engine=2`, and check host CPU.
- **Model failed to load:** check the risk-engine logs for model errors. Re-promote the last good champion through Ops → Rules & models; promotion uses maker-checker.
- Held payments raised during the incident appear in the analyst queue. Brief the fraud-ops supervisor.

## Close
The fail-safe share stays below 1% for 15 minutes.
