"""LedgerService and HoldService — the only way balances change (CLAUDE.md rule 2)."""

from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from pbip_common.errors import Conflict, NotFound
from pbip_common.events import Streams
from pbip_common.ids import uuid7
from pbip_common.money import Money
from prometheus_client import Counter

from payments_core.domain.ledger.model import (
    Direction,
    JournalDraft,
    JournalType,
    Posting,
    SystemAccount,
    apply_postings,
    place_hold,
    release_hold,
    validate_journal,
)
from payments_core.domain.shared.tx import Tx

JOURNALS_POSTED = Counter("ledger_journals_posted_total", "Journals posted", ["type"])

__all__ = [
    "Direction",
    "HoldService",
    "JournalDraft",
    "JournalType",
    "LedgerService",
    "Posting",
    "SystemAccount",
]


class LedgerService:
    """Posts balanced journals inside the caller's transaction."""

    async def post(
        self, tx: Tx, draft: JournalDraft, *, held_releases: dict[UUID, int] | None = None
    ) -> UUID:
        validate_journal(draft)
        ids = [p.ledger_account_id for p in draft.postings]
        locked = await tx.ledger.lock_balances(ids)
        result = apply_postings(locked, draft.postings, held_releases)
        journal_id = uuid7()
        posted_at = tx.clock.now()
        await tx.ledger.save_balances(result.balances.values())
        await tx.ledger.insert_journal(journal_id, draft, posted_at, result.balance_after)
        owners = await tx.ledger.owners(ids)
        for i, p in enumerate(draft.postings):
            owner = owners.get(p.ledger_account_id)
            if owner is None:
                continue
            account_id, customer_id = owner
            bal = result.balances[p.ledger_account_id]
            await tx.events.emit(
                Streams.LEDGER,
                "TransactionPosted",
                {
                    "txn_id": str(uuid7()),
                    "journal_id": str(journal_id),
                    "account_id": str(account_id),
                    "customer_id": str(customer_id),
                    "direction": p.direction.value,
                    "amount": {
                        "amount_minor": p.amount.amount_minor,
                        "currency": p.amount.currency,
                    },
                    "balance_after": {
                        "amount_minor": result.balance_after[i],
                        "currency": p.amount.currency,
                    },
                    "available_after": {
                        "amount_minor": bal.available_minor,
                        "currency": p.amount.currency,
                    },
                    "channel": draft.channel,
                    "merchant": draft.merchant,
                    "merchant_code": draft.merchant_code,
                    "transfer_id": str(draft.transfer_id) if draft.transfer_id else None,
                    "journal_type": draft.type.value,
                    "posted_at": posted_at.isoformat(),
                },
                customer_id=str(customer_id),
            )
        JOURNALS_POSTED.labels(draft.type.value).inc()
        return journal_id


class HoldService:
    """Reserve funds (`available` only), then release or capture into a posting."""

    def __init__(self, ledger: LedgerService, ttl: timedelta = timedelta(days=7)) -> None:
        self._ledger = ledger
        self._ttl = ttl

    async def place(
        self, tx: Tx, ledger_account_id: UUID, amount: Money, transfer_id: UUID | None
    ) -> UUID:
        balances = await tx.ledger.lock_balances([ledger_account_id])
        updated = place_hold(balances[ledger_account_id], amount)
        await tx.ledger.save_balances([updated])
        hold_id = uuid7()
        now = tx.clock.now()
        await tx.ledger.insert_hold(
            hold_id, ledger_account_id, transfer_id, amount.amount_minor, now + self._ttl, now
        )
        return hold_id

    async def release(self, tx: Tx, hold_id: UUID, status: str = "RELEASED") -> None:
        hold = await tx.ledger.lock_hold(hold_id)
        if hold is None:
            raise NotFound("hold not found")
        if hold.status != "ACTIVE":
            raise Conflict(f"hold is {hold.status}")
        balances = await tx.ledger.lock_balances([hold.ledger_account_id])
        updated = release_hold(balances[hold.ledger_account_id], Money(hold.amount_minor))
        await tx.ledger.save_balances([updated])
        await tx.ledger.set_hold_status(hold_id, status, tx.clock.now())

    async def capture(self, tx: Tx, hold_id: UUID, draft: JournalDraft) -> UUID:
        """Post `draft` against the reserved funds. The hold must cover the customer debit."""
        hold = await tx.ledger.lock_hold(hold_id)
        if hold is None:
            raise NotFound("hold not found")
        if hold.status != "ACTIVE":
            raise Conflict(f"hold is {hold.status}")
        debit = sum(
            p.amount.amount_minor
            for p in draft.postings
            if p.ledger_account_id == hold.ledger_account_id and p.direction is Direction.DR
        )
        if debit > hold.amount_minor:
            raise Conflict("capture exceeds the held amount")
        journal_id = await self._ledger.post(
            tx, draft, held_releases={hold.ledger_account_id: hold.amount_minor}
        )
        await tx.ledger.set_hold_status(hold_id, "CAPTURED", tx.clock.now())
        return journal_id
