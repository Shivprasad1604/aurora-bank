import asyncio
import random

import pytest
from payments_core.application.ledger.service import (
    Direction,
    JournalDraft,
    JournalType,
    Posting,
    SystemAccount,
)
from payments_core.bootstrap import Container
from payments_core.infrastructure import tables as t
from pbip_common.errors import InsufficientFunds
from pbip_common.events import EventEnvelope, Streams
from pbip_common.money import Money
from pbip_common.outbox import OutboxRelay
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.integration


def transfer(src, dst, amount: int, channel: str = "TRANSFER") -> JournalDraft:
    return JournalDraft(
        JournalType.TRANSFER,
        (Posting(src, Direction.DR, Money(amount)), Posting(dst, Direction.CR, Money(amount))),
        "test transfer",
        "test",
        channel=channel,
    )


async def balance(c: Container, ledger_id) -> tuple[int, int]:
    async with c.uow() as tx:
        b = (await tx.ledger.lock_balances([ledger_id]))[ledger_id]
    return b.ledger_minor, b.available_minor


async def test_post_moves_money_and_emits_events(container: Container, opener) -> None:
    a = await opener(10_000_00)
    b = await opener(0)
    async with container.uow() as tx:
        await container.ledger.post(
            tx, transfer(a.ledger_account_id, b.ledger_account_id, 2_500_00)
        )
    assert await balance(container, a.ledger_account_id) == (7_500_00, 7_500_00)
    assert await balance(container, b.ledger_account_id) == (2_500_00, 2_500_00)
    relay = OutboxRelay(t.outbox, container.sessionmaker, container.redis, container.clock, "pc")
    assert await relay.run_once() == 3  # 1 seed (b opens at 0) + 2 transfer TransactionPosted
    msgs = await container.redis.xrange(Streams.LEDGER)
    types = [EventEnvelope.from_stream_fields(f).event_type for _, f in msgs]
    assert types.count("TransactionPosted") == 3
    last = EventEnvelope.from_stream_fields(msgs[-1][1])
    assert last.payload["amount"] == {"amount_minor": 2_500_00, "currency": "INR"}
    assert await relay.run_once() == 0  # nothing left


async def test_relay_prunes_only_old_published_rows(container: Container, opener) -> None:
    from datetime import timedelta

    from sqlalchemy import func, select

    a = await opener(1_000_00)
    b = await opener(0)
    relay = OutboxRelay(t.outbox, container.sessionmaker, container.redis, container.clock, "pc")
    await relay.run_once()  # publish the opening events
    async with container.uow() as tx:  # one more event that stays unpublished
        await container.ledger.post(tx, transfer(a.ledger_account_id, b.ledger_account_id, 1_00))

    async def counts() -> tuple[int, int]:
        async with container.sessionmaker() as s:
            pub = (
                await s.execute(
                    select(func.count())
                    .select_from(t.outbox)
                    .where(t.outbox.c.published_at.is_not(None))
                )
            ).scalar_one()
            pending = (
                await s.execute(
                    select(func.count())
                    .select_from(t.outbox)
                    .where(t.outbox.c.published_at.is_(None))
                )
            ).scalar_one()
        return int(pub), int(pending)

    published, pending = await counts()
    assert published >= 1 and pending == 2
    assert await relay.prune() == 0  # within the 24 h retention window
    assert await relay.prune(older_than=timedelta(seconds=-1), batch=1) == published
    assert await counts() == (0, 2)  # unpublished rows are never pruned


async def test_insufficient_funds_rolls_back(container: Container, opener) -> None:
    a = await opener(100)
    b = await opener(0)
    with pytest.raises(InsufficientFunds):
        async with container.uow() as tx:
            await container.ledger.post(tx, transfer(a.ledger_account_id, b.ledger_account_id, 101))
    assert await balance(container, a.ledger_account_id) == (100, 100)


async def test_db_trigger_rejects_unbalanced_journal(container: Container, opener) -> None:
    """Defence in depth: even raw SQL from the app role cannot commit an unbalanced journal."""
    a = await opener(0)
    with pytest.raises(DBAPIError, match="unbalanced"):
        async with container.engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO payments.journals (id, type, narrative, channel, category, "
                    "currency, posted_at, created_by) VALUES (gen_random_uuid(), 'TRANSFER', "
                    "'x', 'X', 'Other', "
                    "'INR', now(), 't') RETURNING id"
                )
            )
            jid = (await conn.execute(text("SELECT id FROM payments.journals LIMIT 1"))).scalar()
            await conn.execute(
                text(
                    "INSERT INTO payments.journal_entries "
                    "VALUES (gen_random_uuid(), :j, :l, 'DR', 5, 0, now())"
                ),
                {"j": jid, "l": a.ledger_account_id},
            )


async def test_app_role_cannot_update_or_delete_history(container: Container, opener) -> None:
    await opener(500)
    for stmt in (
        "UPDATE payments.journal_entries SET amount_minor = 1",
        "DELETE FROM payments.journals",
        "UPDATE audit.audit_events SET action = 'x'",
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with container.engine.begin() as conn:
                await conn.execute(text(stmt))


@pytest.mark.ac("UC04-AC3")
async def test_100_concurrent_debits_never_negative(container: Container, opener) -> None:
    start = 50_000_00
    a = await opener(start)
    sink = await opener(0)
    rng = random.Random(7)
    amounts = [rng.randint(100_00, 1_500_00) for _ in range(100)]

    async def debit(amount: int) -> int:
        try:
            async with container.uow() as tx:
                await container.ledger.post(
                    tx, transfer(a.ledger_account_id, sink.ledger_account_id, amount)
                )
            return amount
        except InsufficientFunds:
            return 0

    results = await asyncio.gather(*(debit(x) for x in amounts))
    succeeded = sum(results)
    assert 0 < succeeded <= start
    assert any(r == 0 for r in results), "test must exercise rejection"
    ledger, available = await balance(container, a.ledger_account_id)
    assert ledger == available == start - succeeded >= 0
    assert (await balance(container, sink.ledger_account_id))[0] == succeeded
    async with container.engine.connect() as conn:
        neg = await conn.scalar(
            text(
                "SELECT count(*) FROM payments.journal_entries WHERE ledger_account_id = :l "
                "AND balance_after_minor < 0"
            ),
            {"l": a.ledger_account_id},
        )
    assert neg == 0


async def test_opposing_transfers_do_not_deadlock(container: Container, opener) -> None:
    """Ascending lock order: A→B and B→A in parallel must all complete."""
    a = await opener(1_000_00)
    b = await opener(1_000_00)

    async def move(src, dst) -> None:
        async with container.uow() as tx:
            await container.ledger.post(tx, transfer(src, dst, 1_00))

    tasks = [
        move(a.ledger_account_id, b.ledger_account_id)
        if i % 2
        else move(b.ledger_account_id, a.ledger_account_id)
        for i in range(60)
    ]
    await asyncio.wait_for(asyncio.gather(*tasks), timeout=60)
    assert (await balance(container, a.ledger_account_id))[0] + (
        await balance(container, b.ledger_account_id)
    )[0] == 2_000_00


async def test_hold_place_release_capture(container: Container, opener) -> None:
    a = await opener(10_000)
    async with container.uow() as tx:
        clearing = await tx.ledger.system_account(SystemAccount.NETWORK_CLEARING)
        h1 = await container.holds.place(tx, a.ledger_account_id, Money(6_000), None)
    assert await balance(container, a.ledger_account_id) == (10_000, 4_000)
    with pytest.raises(InsufficientFunds):
        async with container.uow() as tx:
            await container.holds.place(tx, a.ledger_account_id, Money(4_001), None)
    async with container.uow() as tx:
        await container.holds.capture(tx, h1, transfer(a.ledger_account_id, clearing, 6_000))
    assert await balance(container, a.ledger_account_id) == (4_000, 4_000)
    async with container.uow() as tx:
        h2 = await container.holds.place(tx, a.ledger_account_id, Money(1_000), None)
    async with container.uow() as tx:
        await container.holds.release(tx, h2)
    assert await balance(container, a.ledger_account_id) == (4_000, 4_000)
