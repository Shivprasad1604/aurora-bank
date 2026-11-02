"""Transfer use cases (SPEC UC-04, SPEC 12).

create → risk score → (BLOCKED | AWAITING_AUTH [questionnaire] [OTP]) → confirm →
  HOLD band: HELD (funds reserved, fraud ops decide)
  OWN/INTERNAL: POSTED → COMPLETED
  EXTERNAL: FUNDS_RESERVED → (worker) SENT_TO_NETWORK → callback SETTLED → COMPLETED
                                                       → REJECTED / 30 s timeout → REVERSED
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

import structlog
from pbip_common.auth import Principal
from pbip_common.clock import IST
from pbip_common.errors import IllegalStateTransition, InsufficientFunds, NotFound, ValidationFailed
from pbip_common.events import Streams
from pbip_common.ids import uuid7
from pbip_common.money import Money
from prometheus_client import Counter, Histogram

from payments_core.application.accounts.service import AccountsService, CustomerRef
from payments_core.application.auth_challenges.service import ChallengeService, OtpFailure
from payments_core.application.ledger.service import (
    Direction,
    HoldService,
    JournalDraft,
    JournalType,
    LedgerService,
    Posting,
    SystemAccount,
)
from payments_core.application.notifications.service import NotificationsService
from payments_core.application.payees.service import PayeesService
from payments_core.domain.errors import (
    AccountFrozen,
    AmountTooSmall,
    SameAccount,
    TransferNotActionable,
)
from payments_core.domain.gateways import NetworkGateway, StatusPublisher
from payments_core.domain.payees.model import PayeeStatus
from payments_core.domain.risk import RiskBand, RiskClient, RiskDecision, RiskRequest, max_band
from payments_core.domain.shared.actor import ActorInfo
from payments_core.domain.shared.tx import Tx, UnitOfWork
from payments_core.domain.transfers.model import (
    TERMINAL,
    NextAction,
    TransferStatus,
    TransferType,
    check_limits,
    check_transition,
    fees_for,
    questionnaire_flag,
)
from payments_core.domain.transfers.ports import TransfersRepository

log = structlog.get_logger(__name__)
TRANSFERS = Counter("transfers_total", "Transfer status changes", ["type", "status"])
TRANSFER_VALUE = Counter("transfer_value_minor_total", "Value of completed transfers", ["type"])
SECURITY_EVENTS = Counter("security_events_total", "Security-relevant events", ["kind"])
CONFIRM_LATENCY = Histogram(
    "transfer_confirm_seconds", "Confirm latency", buckets=(0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2)
)

RESCORE_AFTER = timedelta(seconds=120)
NETWORK_TIMEOUT = timedelta(seconds=30)
S = TransferStatus

__all__ = ["CreateTransfer", "OtpFailure", "TransfersService"]


@dataclass(frozen=True, slots=True)
class CreateTransfer:
    source_account_id: UUID
    amount: Money
    reference: str
    payee_id: UUID | None = None
    destination_account_id: UUID | None = None


RISK_MESSAGES = {
    "STEP_UP": "This payment needs a few extra checks before it can go.",
    "HOLD": "We've paused this payment while we check it's safe. We'll update you shortly.",
    "BLOCK": "We've stopped this payment because it looks like fraud. Please contact us.",
}


class TransfersService:
    def __init__(
        self,
        uow: UnitOfWork,
        accounts: AccountsService,
        payees: PayeesService,
        challenges: ChallengeService,
        notifications: NotificationsService,
        ledger: LedgerService,
        holds: HoldService,
        risk: RiskClient,
        network: NetworkGateway,
        publisher: StatusPublisher,
    ) -> None:
        self._uow = uow
        self._accounts = accounts
        self._payees = payees
        self._challenges = challenges
        self._notifications = notifications
        self._ledger = ledger
        self._holds = holds
        self._risk = risk
        self._network = network
        self._publisher = publisher

    @staticmethod
    def repo(tx: Tx) -> TransfersRepository:
        r: TransfersRepository = tx.repo("transfers")
        return r

    # ----------------------------------------------------------------- helpers
    async def _move(
        self,
        tx: Tx,
        t: dict[str, Any],
        to: TransferStatus,
        *,
        reason: str | None,
        actor: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Apply one state transition: check the table, persist, record, emit, push to SSE."""
        current, ttype = S(t["status"]), TransferType(t["type"])
        try:
            check_transition(current, to, ttype)
        except IllegalStateTransition:
            SECURITY_EVENTS.labels("illegal_transfer_transition").inc()
            log.warning(
                "illegal_transfer_transition",
                transfer_id=str(t["id"]),
                from_status=current.value,
                to_status=to.value,
                actor=actor,
            )
            raise
        now = tx.clock.now()
        values = {"status": to.value, "updated_at": now, **(extra or {})}
        if to is S.COMPLETED:
            values["completed_at"] = now
        await self.repo(tx).update(t["id"], values)
        await self.repo(tx).add_event(t["id"], current.value, to.value, reason, actor, now)
        t.update(values)
        payload = {
            "transfer_id": str(t["id"]),
            "customer_id": str(t["customer_id"]),
            "type": ttype.value,
            "from_status": current.value,
            "to_status": to.value,
            "reason": reason,
            "amount": {"amount_minor": t["amount_minor"], "currency": t["currency"]},
            "payee_id": str(t["payee_id"]) if t["payee_id"] else None,
            "risk_band": t.get("risk_band"),
            "risk_decision_source": t.get("risk_decision_source"),
            "risk_score": t.get("risk_score"),
            "risk_assessment_id": str(t["risk_assessment_id"])
            if t.get("risk_assessment_id")
            else None,
            "occurred_at": now.isoformat(),
        }
        await tx.events.emit(
            Streams.TRANSFERS, "TransferStatusChanged", payload, customer_id=str(t["customer_id"])
        )
        TRANSFERS.labels(ttype.value, to.value).inc()
        if to is S.COMPLETED:
            TRANSFER_VALUE.labels(ttype.value).inc(t["amount_minor"])
        publisher, tid = self._publisher, str(t["id"])
        push = {
            "transfer_id": tid,
            "status": to.value,
            "reason": reason,
            "occurred_at": now.isoformat(),
        }

        async def publish() -> None:
            await publisher.publish(tid, push)

        tx.after_commit(publish)

    async def _load(
        self, tx: Tx, customer: CustomerRef, transfer_id: UUID, *, lock: bool = False
    ) -> dict[str, Any]:
        t = await self.repo(tx).get(transfer_id, customer_id=customer.customer_id, for_update=lock)
        if t is None:
            raise NotFound("transfer not found")
        return t

    async def view(self, tx: Tx, t: dict[str, Any]) -> dict[str, Any]:
        events = await self.repo(tx).events(t["id"])
        challenge_exp = None
        if t.get("challenge_id") and t["status"] == S.AWAITING_AUTH.value:
            ch = await tx.repo("challenges").get(t["challenge_id"])
            challenge_exp = ch.expires_at.isoformat() if ch else None
        cur = t["currency"]
        band = t.get("risk_band")
        return {
            "id": str(t["id"]),
            "type": t["type"],
            "status": t["status"],
            "next_action": _next_action(t).value,
            "source_account_id": str(t["source_account_id"]),
            "payee_id": str(t["payee_id"]) if t["payee_id"] else None,
            "destination_account_id": str(t["destination_account_id"])
            if t["destination_account_id"]
            else None,
            "amount": {"amount_minor": t["amount_minor"], "currency": cur},
            "fee": {"amount_minor": t["fee_minor"], "currency": cur},
            "tax": {"amount_minor": t["tax_minor"], "currency": cur},
            "reference": t["reference"],
            "risk_band": band,
            "risk_messages": _risk_messages(band, t.get("risk_reasons")),
            "failure_code": t.get("failure_code"),
            "challenge_expires_at": challenge_exp,
            "created_at": t["created_at"].isoformat(),
            "completed_at": t["completed_at"].isoformat() if t.get("completed_at") else None,
            "events": [
                {
                    "from_status": e["from_status"],
                    "to_status": e["to_status"],
                    "reason": e["reason"],
                    "occurred_at": e["occurred_at"].isoformat(),
                }
                for e in events
            ],
        }

    async def _score(
        self, t: dict[str, Any], payee_age_hours: float | None, flag: bool
    ) -> RiskDecision:
        return await self._risk.score(
            RiskRequest(
                subject_id=t["id"],
                customer_id=t["customer_id"],
                amount_minor=t["amount_minor"],
                transfer_type=t["type"],
                source_account_id=t["source_account_id"],
                payee_id=t["payee_id"],
                payee_age_hours=payee_age_hours,
                device_id=t.get("device_id"),
                city=t.get("city"),
                ip=str(t["ip_address"]) if t.get("ip_address") else None,
                questionnaire_flag=flag,
                currency=t["currency"],
            )
        )

    @staticmethod
    def _risk_fields(d: RiskDecision, band: RiskBand, now: datetime) -> dict[str, Any]:
        return {
            "risk_assessment_id": d.assessment_id,
            "risk_band": band.value,
            "risk_score": d.score,
            "risk_reasons": d.reasons,
            "risk_decision_source": d.decision_source,
            "risk_scored_at": now,
        }

    async def _payee_age(self, tx: Tx, t: dict[str, Any]) -> float | None:
        if not t["payee_id"]:
            return None
        payee = await self._payees.get_usable(tx, t["customer_id"], t["payee_id"])
        return (tx.clock.now() - payee.created_at).total_seconds() / 3600

    # ----------------------------------------------------------------- create
    async def create(
        self,
        tx: Tx,
        principal: Principal,
        actor: ActorInfo,
        cmd: CreateTransfer,
        idempotency_key: str,
        req_hash: str,
    ) -> dict[str, Any]:
        customer = await self._accounts.resolve_customer(tx, principal)
        if customer.outgoing_frozen:
            raise AccountFrozen()  # UC04-AC8
        if (cmd.payee_id is None) == (cmd.destination_account_id is None):
            raise ValidationFailed("give exactly one of payee_id or destination_account_id")
        if len(cmd.reference) > 35:
            raise ValidationFailed("reference is limited to 35 characters")
        source = await self._accounts.owned_account(tx, customer, cmd.source_account_id)
        now = tx.clock.now()
        payee_cooling = False
        payee_age: float | None = None
        dest_id: UUID | None
        if cmd.destination_account_id is not None:
            dest = await self._accounts.owned_account(tx, customer, cmd.destination_account_id)
            if dest.id == source.id:
                raise SameAccount()
            ttype, dest_id = TransferType.OWN, dest.id
        else:
            assert cmd.payee_id is not None
            payee = await self._payees.get_usable(tx, customer.customer_id, cmd.payee_id)
            payee_cooling = payee.status is PayeeStatus.COOLING
            payee_age = (now - payee.created_at).total_seconds() / 3600
            ttype = TransferType.INTERNAL if payee.is_internal else TransferType.EXTERNAL
            dest_id = UUID(payee.internal_account_id) if payee.internal_account_id else None
        amount = cmd.amount
        limits = await tx.repo("limits").for_tier(customer.tier)
        if ttype is TransferType.OWN:
            if amount.amount_minor < limits.min_amount_minor:
                raise AmountTooSmall()
        else:
            ist_midnight = datetime.combine(now.astimezone(IST).date(), time.min, IST)
            usage = await self.repo(tx).usage(
                customer.customer_id,
                ist_midnight.astimezone(UTC),
                cmd.payee_id,
                now - timedelta(hours=24),
            )
            check_limits(amount, limits, usage, payee_cooling)  # UC05-AC3 via PAYEE_COOLING_LIMIT
        fee, tax = fees_for(ttype, amount)
        if source.available_minor < (amount + fee + tax).amount_minor:
            raise InsufficientFunds()
        t: dict[str, Any] = {
            "id": uuid7(),
            "customer_id": customer.customer_id,
            "idempotency_key": idempotency_key,
            "request_hash": req_hash,
            "type": ttype.value,
            "source_account_id": source.id,
            "destination_account_id": dest_id,
            "payee_id": cmd.payee_id,
            "amount_minor": amount.amount_minor,
            "fee_minor": fee.amount_minor,
            "tax_minor": tax.amount_minor,
            "currency": amount.currency,
            "reference": cmd.reference,
            "status": S.INITIATED.value,
            "device_id": actor.device_id,
            "ip_address": actor.ip,
            "city": None,
            "created_at": now,
            "updated_at": now,
            "version": 0,
        }
        await self.repo(tx).insert(t)
        await self.repo(tx).add_event(t["id"], None, S.INITIATED.value, None, "customer", now)
        await tx.events.emit(
            Streams.TRANSFERS,
            "TransferInitiated",
            {
                "transfer_id": str(t["id"]),
                "customer_id": str(customer.customer_id),
                "type": ttype.value,
                "amount": {"amount_minor": amount.amount_minor, "currency": amount.currency},
                "payee_id": str(cmd.payee_id) if cmd.payee_id else None,
                "device_id": actor.device_id,
            },
            customer_id=str(customer.customer_id),
        )
        decision = await self._score({**t, "risk_assessment_id": None}, payee_age, False)
        await self._move(
            tx,
            t,
            S.RISK_SCORED,
            reason=f"risk {decision.band}",
            actor="risk",
            extra=self._risk_fields(decision, decision.band, now),
        )
        if decision.band is RiskBand.BLOCK:
            await self._move(
                tx,
                t,
                S.BLOCKED,
                reason="Blocked by fraud checks",
                actor="risk",
                extra={"failure_code": "RISK_BLOCKED"},
            )
            await self._notifications.notify(
                tx,
                customer.customer_id,
                "TRANSFER_BLOCKED",
                "Payment stopped",
                f"We stopped a payment of {amount} because it looked like fraud. If this was you, "
                "please contact Aurora Bank. If not, freeze your payments in the Security centre.",
                related=f"transfer:{t['id']}",
            )
        else:
            await self._move(tx, t, S.AWAITING_AUTH, reason=None, actor="system")
            if decision.band is not RiskBand.STEP_UP and ttype is not TransferType.OWN:
                await self._issue_otp(tx, t)
        await tx.audit.record(
            "TRANSFER_CREATED",
            "TRANSFER",
            str(t["id"]),
            actor,
            after={
                "type": ttype.value,
                "amount_minor": amount.amount_minor,
                "status": t["status"],
                "risk_band": t.get("risk_band"),
            },
        )
        return await self.view(tx, t)

    async def _issue_otp(self, tx: Tx, t: dict[str, Any]) -> None:
        amount = Money(t["amount_minor"], t["currency"])
        ch = await self._challenges.issue(
            tx,
            t["customer_id"],
            "TRANSFER_CONFIRM",
            t["id"],
            t["amount_minor"],
            t["payee_id"],
            f" of {amount}",
        )
        await self.repo(tx).update(t["id"], {"challenge_id": ch.id})
        t["challenge_id"] = ch.id

    # ------------------------------------------------------------ questionnaire
    async def submit_questionnaire(
        self, principal: Principal, actor: ActorInfo, transfer_id: UUID, answers: dict[str, bool]
    ) -> dict[str, Any]:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            t = await self._load(tx, customer, transfer_id, lock=True)
            if (
                t["status"] != S.AWAITING_AUTH.value
                or t["risk_band"] != RiskBand.STEP_UP.value
                or t.get("scam_questionnaire") is not None
            ):
                raise TransferNotActionable()
            flag = questionnaire_flag(answers)
            values: dict[str, Any] = {"scam_questionnaire": {**answers, "flag": flag}}
            if flag:
                values["risk_band"] = RiskBand.HOLD.value  # any "yes" raises to HOLD
            await self.repo(tx).update(t["id"], values)
            t.update(values)
            await tx.audit.record(
                "SCAM_QUESTIONNAIRE_SUBMITTED",
                "TRANSFER",
                str(t["id"]),
                actor,
                after={"answers": answers, "flag": flag},
            )
            if t["type"] != TransferType.OWN.value:
                await self._issue_otp(tx, t)
            return await self.view(tx, t)

    async def resend_otp(self, principal: Principal, transfer_id: UUID) -> dict[str, Any]:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            t = await self._load(tx, customer, transfer_id)
            if t["status"] != S.AWAITING_AUTH.value or not t.get("challenge_id"):
                raise TransferNotActionable()
            await self._challenges.resend(
                tx,
                t["challenge_id"],
                customer.customer_id,
                f" of {Money(t['amount_minor'], t['currency'])}",
            )
            return await self.view(tx, t)

    # ------------------------------------------------------------------ confirm
    async def confirm(
        self,
        tx: Tx,
        principal: Principal,
        actor: ActorInfo,
        transfer_id: UUID,
        otp_code: str | None,
    ) -> dict[str, Any]:
        """Runs under a row lock on the transfer, so concurrent confirms serialise and only the
        first can post (UC04-AC2). Raises OtpFailure after recording the attempt; the caller
        commits before surfacing it."""
        with CONFIRM_LATENCY.time():
            customer = await self._accounts.resolve_customer(tx, principal)
            t = await self._load(tx, customer, transfer_id, lock=True)
            if t["status"] != S.AWAITING_AUTH.value:
                return await self.view(tx, t)  # already confirmed/cancelled: no second posting
            if customer.outgoing_frozen:
                raise AccountFrozen()
            if _next_action(t) is NextAction.QUESTIONNAIRE:
                raise TransferNotActionable("Please answer the safety questions first.")
            if t["type"] != TransferType.OWN.value:
                if not otp_code:
                    raise ValidationFailed("otp is required")
                try:
                    await self._challenges.verify(
                        tx,
                        t["challenge_id"],
                        otp_code,
                        "TRANSFER_CONFIRM",
                        t["id"],
                        t["amount_minor"],
                        t["payee_id"],
                        customer.customer_id,
                    )
                except OtpFailure as failure:
                    if failure.exhausted:  # UC04-AC5: 3 wrong attempts cancel
                        await self._move(
                            tx,
                            t,
                            S.CANCELLED,
                            reason="Too many incorrect codes",
                            actor="system",
                            extra={"failure_code": "OTP_ATTEMPTS_EXCEEDED"},
                        )
                    raise
            now = tx.clock.now()
            band = RiskBand(t["risk_band"])
            if t["risk_scored_at"] is None or now - t["risk_scored_at"] > RESCORE_AFTER:
                flag = bool((t.get("scam_questionnaire") or {}).get("flag"))
                d = await self._score(t, await self._payee_age(tx, t), flag)
                band = max_band(d.band, RiskBand.HOLD) if flag else d.band
                await self.repo(tx).update(t["id"], self._risk_fields(d, band, now))
                t.update(self._risk_fields(d, band, now))
            if band is RiskBand.BLOCK:
                await self._move(
                    tx,
                    t,
                    S.BLOCKED,
                    reason="Blocked by fraud checks",
                    actor="risk",
                    extra={"failure_code": "RISK_BLOCKED"},
                )
                return await self.view(tx, t)
            await self._move(tx, t, S.AUTHORISED, reason=None, actor="customer")
            await tx.audit.record(
                "TRANSFER_CONFIRMED",
                "TRANSFER",
                str(t["id"]),
                actor,
                after={"risk_band": band.value},
            )
            if band is RiskBand.HOLD:
                await self._hold(tx, t)
                await self._move(tx, t, S.HELD, reason="Held for fraud review", actor="risk")
                await self._notifications.notify(
                    tx,
                    t["customer_id"],
                    "TRANSFER_HELD",
                    "Payment paused for checks",
                    f"Your payment of {Money(t['amount_minor'], t['currency'])} is paused while we "
                    "check it's safe. Your money is reserved and has not left your account.",
                    related=f"transfer:{t['id']}",
                )
                return await self.view(tx, t)
            await self._proceed(tx, t, actor="customer")
            return await self.view(tx, t)

    async def _hold(self, tx: Tx, t: dict[str, Any]) -> None:
        total = Money(t["amount_minor"] + t["fee_minor"] + t["tax_minor"], t["currency"])
        src = await tx.ledger.ledger_account_for(t["source_account_id"])
        hold_id = await self._holds.place(tx, src, total, t["id"])
        await self.repo(tx).update(t["id"], {"hold_id": hold_id})
        t["hold_id"] = hold_id

    async def _proceed(self, tx: Tx, t: dict[str, Any], actor: str) -> None:
        """After authorisation (or release from HELD): post internally, or reserve and send."""
        if t["type"] == TransferType.EXTERNAL.value:
            if not t.get("hold_id"):
                await self._hold(tx, t)
            await self._move(tx, t, S.FUNDS_RESERVED, reason=None, actor=actor)
            await tx.events.emit(
                Streams.COMMANDS,
                "SendExternalPayment",
                {"transfer_id": str(t["id"])},
                customer_id=str(t["customer_id"]),
            )
            return
        draft = await self._transfer_draft(tx, t)
        if t.get("hold_id"):
            await self._holds.capture(tx, t["hold_id"], draft)
        else:
            await self._ledger.post(tx, draft)
        await self._move(tx, t, S.POSTED, reason=None, actor=actor)
        await self._move(tx, t, S.COMPLETED, reason=None, actor=actor)
        await self._notify_completed(tx, t)

    async def _transfer_draft(self, tx: Tx, t: dict[str, Any]) -> JournalDraft:
        src = await tx.ledger.ledger_account_for(t["source_account_id"])
        if t["destination_account_id"]:
            dst = await tx.ledger.ledger_account_for(t["destination_account_id"])
        else:
            dst = await tx.ledger.system_account(SystemAccount.NETWORK_CLEARING)
        amount = Money(t["amount_minor"], t["currency"])
        postings = [Posting(src, Direction.DR, amount), Posting(dst, Direction.CR, amount)]
        fee, tax = Money(t["fee_minor"], t["currency"]), Money(t["tax_minor"], t["currency"])
        if not fee.is_zero:
            postings += [
                Posting(src, Direction.DR, fee + tax),
                Posting(
                    await tx.ledger.system_account(SystemAccount.FEES_INCOME), Direction.CR, fee
                ),
                Posting(
                    await tx.ledger.system_account(SystemAccount.GST_PAYABLE), Direction.CR, tax
                ),
            ]
        narrative = t["reference"] or ("Transfer" if t["type"] != "OWN" else "Own account transfer")
        return JournalDraft(
            JournalType.TRANSFER,
            tuple(postings),
            narrative,
            "transfers",
            transfer_id=t["id"],
            channel="TRANSFER",
        )

    async def _notify_completed(self, tx: Tx, t: dict[str, Any]) -> None:
        amount = Money(t["amount_minor"], t["currency"])
        await self._notifications.notify(
            tx,
            t["customer_id"],
            "TRANSFER_COMPLETED",
            "Payment sent",
            f"Your payment of {amount} has been completed.",
            related=f"transfer:{t['id']}",
        )
        if t["type"] == TransferType.INTERNAL.value and t["destination_account_id"]:
            owner = await tx.ledger.owners(
                [await tx.ledger.ledger_account_for(t["destination_account_id"])]
            )
            for _, customer_id in owner.values():
                await self._notifications.notify(
                    tx,
                    customer_id,
                    "MONEY_RECEIVED",
                    "Money received",
                    f"You received {amount} from another Aurora Bank customer.",
                    related=f"transfer:{t['id']}",
                    email=False,
                )

    # ------------------------------------------------------------------- cancel
    async def cancel(
        self, principal: Principal, actor: ActorInfo, transfer_id: UUID
    ) -> dict[str, Any]:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            t = await self._load(tx, customer, transfer_id, lock=True)
            if t["status"] not in (S.INITIATED.value, S.RISK_SCORED.value, S.AWAITING_AUTH.value):
                raise TransferNotActionable()
            await self._move(
                tx,
                t,
                S.CANCELLED,
                reason="Cancelled by customer",
                actor="customer",
                extra={"failure_code": "CANCELLED_BY_CUSTOMER"},
            )
            await tx.audit.record("TRANSFER_CANCELLED", "TRANSFER", str(t["id"]), actor)
            return await self.view(tx, t)

    # -------------------------------------------------------- held (fraud ops)
    async def release_held(self, tx: Tx, transfer_id: UUID, actor: str) -> dict[str, Any]:
        t = await self.repo(tx).get(transfer_id, for_update=True)
        if t is None:
            raise NotFound("transfer not found")
        if t["status"] != S.HELD.value:
            raise TransferNotActionable()
        await self._proceed(tx, t, actor=actor)
        return t

    async def reject_held(
        self, tx: Tx, transfer_id: UUID, actor: str, reason: str = "Rejected after fraud review"
    ) -> dict[str, Any]:
        t = await self.repo(tx).get(transfer_id, for_update=True)
        if t is None:
            raise NotFound("transfer not found")
        if t["status"] != S.HELD.value:
            raise TransferNotActionable()
        if t.get("hold_id"):
            await self._holds.release(tx, t["hold_id"])
        await self._move(
            tx,
            t,
            S.CANCELLED,
            reason=reason,
            actor=actor,
            extra={"failure_code": "REJECTED_BY_FRAUD_OPS"},
        )
        await self._notifications.notify(
            tx,
            t["customer_id"],
            "TRANSFER_REJECTED",
            "Payment not sent",
            f"We did not send your payment of {Money(t['amount_minor'], t['currency'])} after our "
            "fraud checks. The reserved money is available again.",
            related=f"transfer:{t['id']}",
        )
        return t

    # ----------------------------------------------------------- external saga
    async def send_external(self, transfer_id: UUID) -> None:
        """Command handler (worker). Safe to retry: network submit is idempotent."""
        async with self._uow() as tx:
            t = await self.repo(tx).get(transfer_id, for_update=True)
            if t is None or t["status"] != S.FUNDS_RESERVED.value:
                return
            payee = await self._payees.get_usable(tx, t["customer_id"], t["payee_id"])
            account_number = await self._payees.account_number(tx, t["payee_id"])
            ref = await self._network.submit(
                str(t["id"]), t["amount_minor"], t["currency"], payee.bank_code, account_number
            )
            await self._move(
                tx, t, S.SENT_TO_NETWORK, reason=None, actor="network", extra={"network_ref": ref}
            )

    async def on_network_result(
        self, transfer_id: UUID, status: str, reject_reason: str | None
    ) -> None:
        async with self._uow() as tx:
            t = await self.repo(tx).get(transfer_id, for_update=True)
            if t is None or S(t["status"]) in TERMINAL:
                return  # duplicate or late callback
            if status == "SETTLED":
                await self._settle(tx, t)
            elif status == "REJECTED":
                await self._reverse(
                    tx,
                    t,
                    f"NETWORK_REJECTED:{reject_reason or 'UNKNOWN'}",
                    "The receiving bank returned the payment.",
                )

    async def _settle(self, tx: Tx, t: dict[str, Any]) -> None:
        if t["status"] == S.FUNDS_RESERVED.value:
            await self._move(tx, t, S.SENT_TO_NETWORK, reason=None, actor="network")
        draft = await self._transfer_draft(tx, t)
        await self._holds.capture(tx, t["hold_id"], draft)
        await self._move(tx, t, S.POSTED, reason="Settled by receiving bank", actor="network")
        await self._move(tx, t, S.COMPLETED, reason=None, actor="network")
        await self._notify_completed(tx, t)

    async def _reverse(self, tx: Tx, t: dict[str, Any], code: str, message: str) -> None:
        if t.get("hold_id"):
            await self._holds.release(tx, t["hold_id"])
        await self._move(
            tx, t, S.REVERSED, reason=message, actor="network", extra={"failure_code": code[:40]}
        )
        await self._notifications.notify(
            tx,
            t["customer_id"],
            "TRANSFER_REVERSED",
            "Payment returned",
            f"{message} Your {Money(t['amount_minor'], t['currency'])} is back in your account.",
            related=f"transfer:{t['id']}",
        )

    async def expire_in_flight(self) -> int:
        """UC04-AC6: no settlement within 30 s → ask the network; otherwise reverse."""
        async with self._uow() as tx:
            ids = await self.repo(tx).stale_in_flight(tx.clock.now() - NETWORK_TIMEOUT, 100)
        n = 0
        for tid in ids:
            async with self._uow() as tx:
                t = await self.repo(tx).get(tid, for_update=True)
                if t is None or t["status"] not in (
                    S.FUNDS_RESERVED.value,
                    S.SENT_TO_NETWORK.value,
                ):
                    continue
                remote = None
                if t.get("network_ref"):
                    try:
                        remote = await self._network.status(t["network_ref"])
                    except Exception:
                        log.warning("network_status_unavailable", transfer_id=str(tid))
                if remote is not None and remote.status == "SETTLED":
                    await self._settle(tx, t)
                elif remote is not None and remote.status == "REJECTED":
                    await self._reverse(
                        tx,
                        t,
                        f"NETWORK_REJECTED:{remote.reject_reason}",
                        "The receiving bank returned the payment.",
                    )
                else:
                    await self._reverse(
                        tx, t, "NETWORK_TIMEOUT", "The receiving bank did not respond in time."
                    )
                n += 1
        return n

    # ------------------------------------------------------------------- reads
    async def get(self, principal: Principal, transfer_id: UUID) -> dict[str, Any]:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            return await self.view(tx, await self._load(tx, customer, transfer_id))

    async def list(
        self, principal: Principal, limit: int, after: tuple[datetime, UUID] | None
    ) -> list[dict[str, Any]]:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            rows = await self.repo(tx).list_for_customer(customer.customer_id, limit, after)
            return [await self.view(tx, r) for r in rows]

    async def status_of(self, principal: Principal, transfer_id: UUID) -> str:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            return str((await self._load(tx, customer, transfer_id))["status"])


def _next_action(t: dict[str, Any]) -> NextAction:
    if t["status"] != S.AWAITING_AUTH.value:
        return NextAction.NONE
    if t.get("risk_band") == RiskBand.STEP_UP.value and t.get("scam_questionnaire") is None:
        return NextAction.QUESTIONNAIRE
    return NextAction.CONFIRM if t["type"] == TransferType.OWN.value else NextAction.OTP


def _risk_messages(band: str | None, reasons: list[dict[str, Any]] | None) -> list[str]:
    if band is None or band == RiskBand.ALLOW.value:
        return []
    out = [RISK_MESSAGES[band]]
    out += [str(r["text"]) for r in (reasons or [])[:2] if r.get("text")]
    return out
