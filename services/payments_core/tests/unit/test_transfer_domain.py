from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from payments_core.domain import otp
from payments_core.domain.errors import OtpAttemptsExceeded, OtpExpired, OtpInvalid
from payments_core.domain.payees.model import NameCheckResult, mask_name, name_check, normalise_name
from payments_core.domain.risk import RiskBand, RiskRequest, band_for, failsafe_decision
from payments_core.domain.transfers.model import (
    TERMINAL,
    TRANSITIONS,
    TransferStatus,
    TransferType,
    check_transition,
    external_fee,
    questionnaire_flag,
)
from pbip_common.errors import IllegalStateTransition
from pbip_common.money import Money

S = TransferStatus


@pytest.mark.parametrize("ttype", list(TransferType))
@pytest.mark.parametrize("current", list(TransferStatus))
@pytest.mark.parametrize("target", list(TransferStatus))
def test_transition_table_exhaustive(ttype: TransferType, current: S, target: S) -> None:
    allowed = target in TRANSITIONS[current]
    network_only = target in (S.FUNDS_RESERVED, S.SENT_TO_NETWORK)
    if ttype is not TransferType.EXTERNAL and network_only:
        allowed = False
    if ttype is TransferType.EXTERNAL and current in (S.AUTHORISED, S.HELD) and target is S.POSTED:
        allowed = False
    if allowed:
        check_transition(current, target, ttype)
    else:
        with pytest.raises(IllegalStateTransition):
            check_transition(current, target, ttype)


def test_terminal_states_have_no_exits() -> None:
    assert all(not TRANSITIONS[s] for s in TERMINAL)


@pytest.mark.parametrize(
    ("amount", "fee", "tax"), [(9_999_99, 250, 45), (10_000_00, 500, 90), (1_00, 250, 45)]
)
def test_external_fee(amount: int, fee: int, tax: int) -> None:
    assert external_fee(Money(amount)) == (Money(fee), Money(tax))


def test_questionnaire() -> None:
    assert not questionnaire_flag(
        {"asked_to_move_money": False, "contacted_unexpectedly": False, "promised_returns": False}
    )
    assert questionnaire_flag({"promised_returns": True})


@pytest.mark.parametrize(
    ("entered", "holder", "result"),
    [
        ("Rahul Mehta", "Rahul Mehta", NameCheckResult.MATCH),
        ("mehta rahul", "Mr. Rahul Mehta", NameCheckResult.MATCH),
        ("Mira Iyer", "Meera Iyer", NameCheckResult.CLOSE_MATCH),
        ("Aurora Safe Account", "Kavya Iyer", NameCheckResult.NO_MATCH),
        ("Anyone", None, NameCheckResult.NOT_FOUND),
    ],
)
def test_name_check(entered: str, holder: str | None, result: NameCheckResult) -> None:
    assert name_check(entered, holder)[0] is result


def test_normalise_and_mask() -> None:
    assert normalise_name("  Dr.  José   D'Souza ") == "jose d souza"
    assert mask_name("Rahul Mehta") == "Rahul M****"


def _challenge(now: datetime) -> otp.Challenge:
    cid = uuid4()
    return otp.Challenge(
        cid,
        uuid4(),
        "TRANSFER_CONFIRM",
        uuid4(),
        "b" * 64,
        otp.code_hash(b"p", cid, "123456"),
        0,
        3,
        0,
        now,
        now + otp.OTP_TTL,
        None,
    )


def test_otp_verify_paths() -> None:
    now = datetime(2026, 1, 1, tzinfo=UTC)
    ch = _challenge(now)
    with pytest.raises(OtpInvalid):
        otp.verify(ch, b"p", "123456", "c" * 64, now)  # right code, wrong binding
    otp.verify(ch, b"p", "123456", "b" * 64, now)
    assert ch.consumed_at == now
    ch = _challenge(now)
    with pytest.raises(OtpExpired):
        otp.verify(ch, b"p", "123456", "b" * 64, now + timedelta(minutes=5))
    ch = _challenge(now)
    for _ in range(2):
        with pytest.raises(OtpInvalid):
            otp.verify(ch, b"p", "000000", "b" * 64, now)
    with pytest.raises(OtpAttemptsExceeded):
        otp.verify(ch, b"p", "000000", "b" * 64, now)


def test_bands_and_failsafe() -> None:
    assert [band_for(s) for s in (0, 299, 300, 599, 600, 849, 850, 1000)] == [
        RiskBand.ALLOW,
        RiskBand.ALLOW,
        RiskBand.STEP_UP,
        RiskBand.STEP_UP,
        RiskBand.HOLD,
        RiskBand.HOLD,
        RiskBand.BLOCK,
        RiskBand.BLOCK,
    ]

    def req(amount: int, age_h: float | None, ttype: str = "EXTERNAL") -> RiskRequest:
        return RiskRequest(
            uuid4(), uuid4(), amount, ttype, uuid4(), uuid4(), age_h, None, None, None
        )

    assert failsafe_decision(req(10_000_00, 31 * 24)).band is RiskBand.ALLOW
    assert failsafe_decision(req(10_000_01, 31 * 24)).band is RiskBand.STEP_UP
    assert failsafe_decision(req(5_000_00, 2)).band is RiskBand.STEP_UP
    assert failsafe_decision(req(1_00_000_01, 999)).band is RiskBand.HOLD
    assert failsafe_decision(req(5_00_000_00, None, "OWN")).band is RiskBand.ALLOW
    d = failsafe_decision(req(5_000_00, 2))
    assert d.decision_source == "FAILSAFE" and d.reasons[0]["code"] == "ENGINE_UNAVAILABLE"
