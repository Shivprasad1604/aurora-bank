# ReconciliationBreak

**Fires when** the latest ledger reconciliation run reports breaks (`reconciliation_last_breaks > 0`). Reconciliation checks that every journal balances, that each account balance equals the sum of its entries, and that no balance is negative.

**Impact:** a possible money-integrity defect. **Treat it as a P1** until it is proven benign.

## Diagnose
1. Find the latest run and its breaks in the payments-worker logs (`event: reconciliation_*`). Each break names its account or journal.
2. Verify the audit hash chain (see `docs/ops/support-guide.md`).
3. Find the journals that caused the break, and the request `trace_id` recorded with them.

## Act
- Freeze the affected customer's outgoing payments (case action `FREEZE`) if money could move further.
- Correct only through `LedgerService.post` with a reversal or adjusting journal, approved by two people. Journals and entries are insert-only; **never** update or delete them.
- Write a post-incident review. A reconciliation break always gets one.
