from datetime import timedelta

import pytest
from payments_core.application.ledger.service import Direction, JournalDraft, JournalType, Posting
from payments_core.bootstrap import Container
from payments_core.infrastructure import tables as t
from payments_core.workers.consumers import AuditWriter
from pbip_common.events import EventEnvelope, Streams
from pbip_common.money import Money
from pbip_common.outbox import OutboxRelay
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.integration


async def _some_activity(c: Container, opener) -> None:
    a = await opener(5_000_00)
    b = await opener(1_000_00)
    for amount in (1_00, 250_00, 99_99):
        async with c.uow() as tx:
            await c.ledger.post(
                tx,
                JournalDraft(
                    JournalType.TRANSFER,
                    (
                        Posting(a.ledger_account_id, Direction.DR, Money(amount)),
                        Posting(b.ledger_account_id, Direction.CR, Money(amount)),
                    ),
                    "x",
                    "test",
                ),
            )


@pytest.mark.ac("UC04-AC4")
async def test_reconciliation_zero_breaks(container: Container, opener) -> None:
    await _some_activity(container, opener)
    result = await container.reconciliation.run()
    assert result.report.journals_checked == 5
    assert result.report.breaks == 0


@pytest.mark.ac("UC04-AC4")
async def test_reconciliation_detects_corrupted_journal(
    container: Container, opener, admin_engine: AsyncEngine
) -> None:
    await _some_activity(container, opener)
    # Corrupt deliberately as superuser, bypassing the deferred trigger.
    async with admin_engine.connect() as conn:
        await conn.execute(
            text("ALTER TABLE payments.journal_entries DISABLE TRIGGER trg_journal_balanced")
        )
        await conn.execute(
            text(
                "UPDATE payments.journal_entries SET amount_minor = amount_minor + 1 "
                "WHERE id = (SELECT id FROM payments.journal_entries "
                "WHERE direction = 'CR' LIMIT 1)"
            )
        )
        await conn.execute(
            text("ALTER TABLE payments.journal_entries ENABLE TRIGGER trg_journal_balanced")
        )
    result = await container.reconciliation.run()
    assert len(result.report.unbalanced_journals) == 1
    assert len(result.report.balance_mismatches) == 1  # the credited balance no longer matches
    assert result.report.breaks == 2


@pytest.mark.ac("UC04-AC4")
async def test_reconciliation_detects_balance_drift(
    container: Container, opener, admin_engine: AsyncEngine
) -> None:
    a = await opener(1_000)
    async with admin_engine.connect() as conn:
        await conn.execute(
            text(
                "UPDATE payments.balances SET ledger_minor = ledger_minor + 7, "
                "available_minor = available_minor + 7 WHERE ledger_account_id = :l"
            ),
            {"l": a.ledger_account_id},
        )
    result = await container.reconciliation.run()
    assert result.report.balance_mismatches[0]["ledger_account_id"] == str(a.ledger_account_id)


async def test_reconciliation_expires_stale_holds(container: Container, opener) -> None:
    a = await opener(1_000)
    async with container.uow() as tx:
        await container.holds.place(tx, a.ledger_account_id, Money(400), None)
    container.clock.advance(timedelta(days=8))  # type: ignore[attr-defined]
    result = await container.reconciliation.run()
    assert result.report.expired_holds == 1
    async with container.uow() as tx:
        b = (await tx.ledger.lock_balances([a.ledger_account_id]))[a.ledger_account_id]
    assert b.available_minor == 1_000


async def _write_audit(c: Container, n: int) -> None:
    from payments_core.domain.shared.actor import ActorInfo

    for i in range(n):
        async with c.uow() as tx:
            await tx.audit.record(
                "TEST_ACTION",
                "THING",
                str(i),
                ActorInfo("STAFF", "s1", "10.0.0.1"),
                before={"v": i},
                after={"v": i + 1},
                reason="test",
            )
    relay = OutboxRelay(t.outbox, c.sessionmaker, c.redis, c.clock, "pc")
    await relay.run_once()
    writer = AuditWriter(c)
    await writer.ensure_group()
    while await writer.poll_once(block_ms=10):
        pass


async def test_audit_chain_append_and_verify(container: Container) -> None:
    await _write_audit(container, 12)
    v = await container.audit.verify()
    assert v.valid and v.checked == 12


async def test_audit_writer_is_idempotent(container: Container) -> None:
    await _write_audit(container, 2)
    # Re-deliver the same stream messages: processed_events must prevent duplicates.
    msgs = await container.redis.xrange(Streams.AUDIT)
    writer = AuditWriter(container)
    for _, fields in msgs:
        await writer.handle(EventEnvelope.from_stream_fields(fields))
    assert (await container.audit.verify()).checked == 2


async def test_audit_tamper_detected(container: Container, admin_engine: AsyncEngine) -> None:
    await _write_audit(container, 5)
    async with admin_engine.connect() as conn:
        await conn.execute(text("UPDATE audit.audit_events SET reason = 'edited' WHERE seq = 3"))
    v = await container.audit.verify()
    assert not v.valid and v.first_broken_seq == 3
