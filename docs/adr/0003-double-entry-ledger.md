# ADR 0003 — Double-entry ledger design

- **Status:** Accepted
- **Date:** 2026-11-03

## Context

Balances must never be wrong, never go negative for customer accounts, and must be explainable entry by entry. Concurrent debits (UC04-AC3) and duplicate confirms (UC04-AC2) must not corrupt state.

## Decision

- **Model:** `ledger_accounts` (customer accounts plus system accounts `NETWORK_CLEARING`, `SUSPENSE`, `FEES_INCOME`, `GST_PAYABLE`, `FRAUD_WRITE_OFF`, `SEED_FUNDING`). Each posting is a `journal` with ≥ 2 `journal_entries` (`DR`/`CR`, `amount_minor > 0`).
- **Invariants:**
  - Σ DR = Σ CR per journal. This is checked in `LedgerService.post` **and** by a deferred constraint trigger at commit.
  - Journals and entries are **insert-only**. The runtime DB role has no `UPDATE`/`DELETE` on them. Corrections are reversal journals.
  - Customer `available_minor ≥ 0` after every posting and hold, enforced in code under row locks and by a `CHECK` constraint.
- **Balances table:** `balances(ledger_account_id, ledger_minor, available_minor, version)` is a materialised running balance, updated in the same transaction as the entries. Reconciliation proves `balance = Σ entries`.
- **Concurrency:** `LedgerService.post` locks every affected `balances` row with `SELECT … FOR UPDATE` in **ascending `ledger_account_id` order**, which rules out deadlocks between concurrent postings. Holds use the same lock order.
- **Holds:** `HoldService.place` reduces `available_minor` only. `capture` turns a hold into a posting. `release` restores `available_minor`. Stale holds are expired by reconciliation.
- **Sign convention:** customer accounts are liabilities for the bank. A customer debit (`DR`) reduces their balance and a credit (`CR`) increases it. System accounts may run negative (for example, `SEED_FUNDING` and `NETWORK_CLEARING` are contra accounts).
- **Money:** `BIGINT` minor units plus `currency CHAR(3)`. A journal is single-currency.
- **Reconciliation:** nightly and on demand. It checks journal balance, recomputes balances from entries, expires holds and compares mock-network settlements with completed external transfers. Results go to `reconciliation_runs`, and breaks increment `reconciliation_breaks_total`.

## Consequences

- Reads are O(1) (balances table). Correctness is provable from entries.
- Lock ordering serialises postings per account. Throughput per account is bounded, which is fine for retail volumes.
- History is immutable. Mistakes become visible reversal journals, never edits.
