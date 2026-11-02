# ADR 0001 — payments_core as a modular monolith

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

Accounts, ledger, payees, transfers, limits, OTP challenges, notifications, fraud operations (alerts, cases), audit, outbox and reconciliation all change money or money-adjacent state. Many use cases span several of them in **one atomic step**. For example, confirming a transfer verifies the OTP, posts a journal, changes the transfer state, writes an audit event and enqueues events. Splitting these into separate services would turn every such step into a distributed saga, with compensations, eventual consistency on balances and a much larger failure surface. The team is small and the platform runs on a single VM.

## Decision

Build `payments_core` as one deployable service with strict internal modules:

- One Python package per module under `api/`, `application/`, `domain/` and `infrastructure/` layers.
- Modules call each other **only through the module's `service.py`** (an application-layer facade). Never through another module's repositories or tables.
- Layering `api → application → domain ← infrastructure` is enforced by `import-linter` contracts in CI. The domain layer is pure Python with no I/O.
- Each module owns its tables. `fraud_ops`, `audit` and `network` get their own Postgres schemas, so they can be extracted later.
- `mock_network` is mounted in the same process, but payments_core calls it **over HTTP** through a client interface, so it behaves like the external system it simulates.

`risk_engine` and `intelligence` stay separate services. Each has a different scaling profile (latency-critical scoring, and batch or LLM workloads) and a separate failure domain (the fail-safe policy assumes the risk engine can be down).

## Consequences

- Money operations stay ACID in one Postgres transaction, with no distributed transactions.
- Module boundaries are explicit and tested, so extracting `fraud_ops` later is mechanical.
- One deploy unit for most of the business logic. Scaling is horizontal (stateless replicas behind compose `--scale`).
- Risk: boundaries can still erode through shared DB access. This is mitigated by import-linter plus a review checklist item.
