from uuid import uuid4

import pytest
from hypothesis import given
from hypothesis import strategies as st
from payments_core.domain.ledger.model import (
    BalanceState,
    Direction,
    JournalDraft,
    JournalType,
    LedgerKind,
    Posting,
    apply_postings,
    place_hold,
    release_hold,
    validate_journal,
)
from pbip_common.errors import InsufficientFunds, ValidationFailed
from pbip_common.money import Money

A, B, SYS = uuid4(), uuid4(), uuid4()


def draft(*postings: Posting) -> JournalDraft:
    return JournalDraft(JournalType.TRANSFER, postings, "t", "test")


def test_balanced_journal_ok() -> None:
    validate_journal(
        draft(Posting(A, Direction.DR, Money(100)), Posting(B, Direction.CR, Money(100)))
    )


@pytest.mark.parametrize(
    "postings",
    [
        (Posting(A, Direction.DR, Money(100)),),
        (Posting(A, Direction.DR, Money(100)), Posting(B, Direction.CR, Money(99))),
        (Posting(A, Direction.DR, Money(0)), Posting(B, Direction.CR, Money(0))),
        (Posting(A, Direction.DR, Money(100)), Posting(B, Direction.CR, Money(100, "USD"))),
    ],
)
def test_invalid_journals(postings: tuple[Posting, ...]) -> None:
    with pytest.raises(ValidationFailed):
        validate_journal(draft(*postings))


def _balances(a: int, b: int = 0) -> dict:
    return {
        A: BalanceState(A, LedgerKind.CUSTOMER, a, a),
        B: BalanceState(B, LedgerKind.CUSTOMER, b, b),
        SYS: BalanceState(SYS, LedgerKind.SYSTEM, 0, 0),
    }


def test_insufficient_funds() -> None:
    with pytest.raises(InsufficientFunds):
        apply_postings(
            _balances(50),
            (Posting(A, Direction.DR, Money(51)), Posting(B, Direction.CR, Money(51))),
        )


def test_system_accounts_may_go_negative() -> None:
    r = apply_postings(
        _balances(0), (Posting(SYS, Direction.DR, Money(500)), Posting(A, Direction.CR, Money(500)))
    )
    assert r.balances[SYS].ledger_minor == -500
    assert r.balances[A].ledger_minor == 500
    assert r.balance_after == {0: -500, 1: 500}


@pytest.mark.ac("UC04-AC3")
@given(start=st.integers(0, 10**9), debits=st.lists(st.integers(1, 10**8), max_size=60))
def test_balance_never_negative_property(start: int, debits: list[int]) -> None:
    """Applying any sequence of debits (rejecting those that overdraw) never goes negative and
    conserves money across the two accounts."""
    bal = _balances(start)
    for amount in debits:
        try:
            bal = apply_postings(
                bal,
                (Posting(A, Direction.DR, Money(amount)), Posting(B, Direction.CR, Money(amount))),
            ).balances
        except InsufficientFunds:
            continue
        assert bal[A].available_minor >= 0
        assert bal[A].ledger_minor >= 0
    assert bal[A].ledger_minor + bal[B].ledger_minor == start


def test_apply_does_not_mutate_input() -> None:
    bal = _balances(100)
    apply_postings(bal, (Posting(A, Direction.DR, Money(10)), Posting(B, Direction.CR, Money(10))))
    assert bal[A].ledger_minor == 100


def test_holds_change_available_only() -> None:
    b = BalanceState(A, LedgerKind.CUSTOMER, 1000, 1000)
    held = place_hold(b, Money(300))
    assert (held.ledger_minor, held.available_minor) == (1000, 700)
    with pytest.raises(InsufficientFunds):
        place_hold(held, Money(701))
    released = release_hold(held, Money(300))
    assert released.available_minor == 1000


def test_capture_uses_held_funds() -> None:
    bal = _balances(1000)
    bal[A] = place_hold(bal[A], Money(1000))  # everything reserved
    with pytest.raises(InsufficientFunds):
        apply_postings(
            bal, (Posting(A, Direction.DR, Money(1000)), Posting(B, Direction.CR, Money(1000)))
        )
    r = apply_postings(
        bal,
        (Posting(A, Direction.DR, Money(1000)), Posting(B, Direction.CR, Money(1000))),
        held_releases={A: 1000},
    )
    assert (r.balances[A].ledger_minor, r.balances[A].available_minor) == (0, 0)
