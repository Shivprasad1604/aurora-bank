"""Fraud alert & case management (SPEC UC-10)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

import structlog
from pbip_common.auth import Principal, Role
from pbip_common.errors import Conflict, Forbidden, NotFound, ValidationFailed
from pbip_common.events import Streams
from pbip_common.ids import uuid7
from pbip_common.money import Money
from prometheus_client import Counter, Gauge

from payments_core.application.accounts.service import AccountsService
from payments_core.application.ledger.service import (
    Direction,
    JournalDraft,
    JournalType,
    LedgerService,
    Posting,
    SystemAccount,
)
from payments_core.application.notifications.service import NotificationsService
from payments_core.application.transfers.service import TransfersService
from payments_core.domain.fraud_ops.model import (
    AUTO_RELEASE_MAX_SCORE,
    CASE_LINK_WINDOW,
    OPEN_ALERT,
    AlertStatus,
    CaseStatus,
    Outcome,
    Priority,
    check_alert,
    ensure_maker_checker,
    mask_display_name,
    needs_close_approval,
    priority_for,
    sla_due,
)
from payments_core.domain.shared.actor import ActorInfo
from payments_core.domain.shared.tx import Tx, UnitOfWork

log = structlog.get_logger(__name__)
SLA_BREACHES = Counter("sla_breaches_total", "Alert SLA breaches", ["kind", "priority"])
ALERTS_RAISED = Counter("alerts_raised_total", "Fraud alerts raised", ["priority"])
ALERTS_OPEN = Gauge("alerts_open", "Open alerts", ["priority"], multiprocess_mode="livemax")
ANALYSTS = (Role.FRAUD_ANALYST, Role.FRAUD_SUPERVISOR)
READERS = (Role.FRAUD_ANALYST, Role.FRAUD_SUPERVISOR, Role.COMPLIANCE_OFFICER)
ACTIONS = {"RELEASE_PAYMENT", "REJECT_PAYMENT", "BLOCK_PAYEE", "FREEZE", "UNFREEZE", "REIMBURSE"}

__all__ = ["FraudOpsService"]


def _j(v: Any) -> Any:
    if isinstance(v, UUID):
        return str(v)
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: _j(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_j(x) for x in v]
    return v


def _staff_actor(p: Principal) -> ActorInfo:
    return ActorInfo("STAFF", p.subject, p.ip, None, p.device_id)


class FraudOpsService:
    def __init__(
        self,
        uow: UnitOfWork,
        accounts: AccountsService,
        transfers: TransfersService,
        ledger: LedgerService,
        notifications: NotificationsService,
    ) -> None:
        self._uow = uow
        self._accounts = accounts
        self._transfers = transfers
        self._ledger = ledger
        self._notifications = notifications

    @staticmethod
    def repo(tx: Tx) -> Any:
        return tx.repo("fraud_ops")

    # ------------------------------------------------------------ alerts in
    async def raise_alert(
        self,
        event_id: UUID,
        customer_id: UUID,
        *,
        subject_type: str,
        band: str | None,
        score: int,
        reasons: list[dict[str, Any]],
        transfer_id: UUID | None,
        assessment_id: UUID | None,
        amount_minor: int,
    ) -> bool:
        """Create an alert (idempotent per source event) and link it to a case."""
        async with self._uow() as tx:
            repo = self.repo(tx)
            now = tx.clock.now()
            priority = priority_for(band, score)
            pickup, resolve = sla_due(priority, now)
            case = await repo.open_case_for(customer_id, now - CASE_LINK_WINDOW)
            new_case = case is None
            if new_case:
                case = {
                    "id": uuid7(),
                    "customer_id": customer_id,
                    "status": CaseStatus.OPEN.value,
                    "priority": priority.value,
                    "amount_at_risk_minor": amount_minor,
                    "created_at": now,
                    "updated_at": now,
                    "version": 0,
                }
            alert_id = uuid7()
            inserted = (
                await repo.insert_alert(
                    {
                        "id": alert_id,
                        "customer_id": customer_id,
                        "risk_assessment_id": assessment_id,
                        "transfer_id": transfer_id,
                        "subject_type": subject_type,
                        "score": score,
                        "band": band,
                        "reasons": reasons,
                        "amount_minor": amount_minor,
                        "priority": priority.value,
                        "status": AlertStatus.NEW.value,
                        "queue": "fraud",
                        "sla_pickup_due": pickup,
                        "sla_resolve_due": resolve,
                        "customer_response": "NONE",
                        "case_id": case["id"],
                        "source_event_id": event_id,
                        "created_at": now,
                        "updated_at": now,
                        "version": 0,
                    }
                )
                if not new_case
                else None
            )
            if new_case:
                await repo.insert_case(case)
                inserted = await repo.insert_alert(
                    {
                        "id": alert_id,
                        "customer_id": customer_id,
                        "risk_assessment_id": assessment_id,
                        "transfer_id": transfer_id,
                        "subject_type": subject_type,
                        "score": score,
                        "band": band,
                        "reasons": reasons,
                        "amount_minor": amount_minor,
                        "priority": priority.value,
                        "status": AlertStatus.NEW.value,
                        "queue": "fraud",
                        "sla_pickup_due": pickup,
                        "sla_resolve_due": resolve,
                        "customer_response": "NONE",
                        "case_id": case["id"],
                        "source_event_id": event_id,
                        "created_at": now,
                        "updated_at": now,
                        "version": 0,
                    }
                )
                await repo.add_event(case["id"], "CASE_OPENED", "system", {}, now)
                await tx.events.emit(
                    Streams.CASES,
                    "CaseOpened",
                    {"case_id": str(case["id"]), "customer_id": str(customer_id)},
                    customer_id=str(customer_id),
                )
            if not inserted:
                return False  # duplicate delivery of the same source event
            if not new_case:
                await repo.update_case(
                    case["id"],
                    amount_at_risk_minor=case["amount_at_risk_minor"] + amount_minor,
                    updated_at=now,
                    priority=_max_priority(case["priority"], priority.value),
                )
            await repo.add_event(
                case["id"],
                "ALERT_RAISED",
                "system",
                {
                    "alert_id": str(alert_id),
                    "priority": priority.value,
                    "band": band,
                    "score": score,
                    "transfer_id": str(transfer_id) if transfer_id else None,
                },
                now,
            )
            await tx.events.emit(
                Streams.ALERTS,
                "FraudAlertRaised",
                {
                    "alert_id": str(alert_id),
                    "case_id": str(case["id"]),
                    "customer_id": str(customer_id),
                    "priority": priority.value,
                    "band": band,
                    "score": score,
                    "subject_type": subject_type,
                },
                customer_id=str(customer_id),
            )
            await tx.audit.record(
                "ALERT_RAISED",
                "ALERT",
                str(alert_id),
                ActorInfo.system("risk"),
                after={"priority": priority.value, "band": band, "score": score},
            )
            what = (
                f"a payment of {Money(amount_minor)}"
                if transfer_id
                else "a new payee"
                if subject_type == "PAYEE_ADD"
                else "a sign-in"
            )
            await self._notifications.notify(
                tx,
                customer_id,
                "SECURITY_ALERT",
                "Was this you?",
                f"We noticed {what} that looks unusual. Open the Security centre and tap "
                "'Yes, it was me' or 'No, it wasn't me'. Aurora Bank will never ask for your OTP.",
                related=f"alert:{alert_id}",
            )
            ALERTS_RAISED.labels(priority.value).inc()
            return True

    # -------------------------------------------------------------- customer
    async def customer_alerts(self, principal: Principal) -> list[dict[str, Any]]:
        async with self._uow() as tx:
            c = await self._accounts.resolve_customer(tx, principal)
            rows = await self.repo(tx).alerts_for_customer(c.customer_id)
        return [
            {
                "id": str(a["id"]),
                "status": a["status"],
                "priority": a["priority"],
                "subject_type": a["subject_type"],
                "transfer_id": str(a["transfer_id"]) if a["transfer_id"] else None,
                "amount": {"amount_minor": a["amount_minor"], "currency": "INR"},
                "reasons": [r.get("text") for r in a["reasons"]][:3],
                "customer_response": a["customer_response"],
                "created_at": a["created_at"].isoformat(),
            }
            for a in rows
        ]

    async def respond(
        self, principal: Principal, actor: ActorInfo, alert_id: UUID, response: str
    ) -> dict[str, Any]:
        if response not in ("CONFIRMED", "NOT_ME"):
            raise ValidationFailed("response must be CONFIRMED or NOT_ME")
        async with self._uow() as tx:
            c = await self._accounts.resolve_customer(tx, principal)
            repo = self.repo(tx)
            a = await repo.alert(alert_id, lock=True)
            if a is None or a["customer_id"] != c.customer_id:
                raise NotFound("alert not found")
            if a["customer_response"] != "NONE":
                return {"alert_id": str(alert_id), "customer_response": a["customer_response"]}
            now = tx.clock.now()
            values: dict[str, Any] = {
                "customer_response": response,
                "customer_responded_at": now,
                "updated_at": now,
            }
            outcome = "RECORDED"
            if response == "NOT_ME":
                # UC10-AC1: freeze immediately, in this transaction; escalate to CRITICAL.
                await repo.set_frozen(c.customer_id, True, "Customer reported 'Not me'", now)
                pickup, resolve = sla_due(Priority.CRITICAL, now)
                values.update(
                    priority=Priority.CRITICAL.value, sla_pickup_due=pickup, sla_resolve_due=resolve
                )
                await repo.update_case(
                    a["case_id"], priority=Priority.CRITICAL.value, updated_at=now
                )
                await tx.audit.record(
                    "CUSTOMER_FREEZE",
                    "CUSTOMER",
                    str(c.customer_id),
                    actor,
                    before={"outgoing_frozen": False},
                    after={"outgoing_frozen": True},
                    reason="Not me",
                )
                outcome = "FROZEN"
                await self._notifications.notify(
                    tx,
                    c.customer_id,
                    "ACCOUNT_FROZEN",
                    "Outgoing payments frozen",
                    "Thanks for telling us. We've frozen outgoing payments and a fraud specialist "
                    "will contact you. Your money is safe.",
                    related=f"alert:{alert_id}",
                )
            elif (
                a["transfer_id"]
                and a["score"] < AUTO_RELEASE_MAX_SCORE
                and await self._is_held(tx, a["transfer_id"])
            ):
                # UC10-AC2: confirmation releases only lower-risk holds.
                await self._transfers.release_held(tx, a["transfer_id"], "customer-confirmed")
                values.update(status=AlertStatus.AUTO_CLOSED.value, resolved_at=now)
                await repo.upsert_label(
                    "TRANSFER", str(a["transfer_id"]), "GENUINE", "CUSTOMER", a["case_id"], now
                )
                outcome = "RELEASED"
            await repo.update_alert(alert_id, **values)
            await repo.add_event(
                a["case_id"],
                "CUSTOMER_RESPONDED",
                f"customer:{c.customer_id}",
                {"alert_id": str(alert_id), "response": response, "outcome": outcome},
                now,
            )
            await tx.events.emit(
                Streams.ALERTS,
                "AlertCustomerResponded",
                {"alert_id": str(alert_id), "response": response, "outcome": outcome},
                customer_id=str(c.customer_id),
            )
            return {"alert_id": str(alert_id), "customer_response": response, "outcome": outcome}

    async def _is_held(self, tx: Tx, transfer_id: UUID) -> bool:
        t = await self._transfers.repo(tx).get(transfer_id)
        return t is not None and t["status"] == "HELD"

    async def self_freeze(self, principal: Principal, actor: ActorInfo) -> dict[str, Any]:
        async with self._uow() as tx:
            c = await self._accounts.resolve_customer(tx, principal)
            now = tx.clock.now()
            await self.repo(tx).set_frozen(c.customer_id, True, "Frozen by customer", now)
            await tx.audit.record(
                "CUSTOMER_FREEZE",
                "CUSTOMER",
                str(c.customer_id),
                actor,
                before={"outgoing_frozen": c.outgoing_frozen},
                after={"outgoing_frozen": True},
                reason="self-service",
            )
            return {"outgoing_frozen": True}

    # ------------------------------------------------------------- staff
    async def _staff(self, tx: Tx, p: Principal) -> dict[str, Any]:
        p.require(*READERS)
        staff: dict[str, Any] = await self.repo(tx).ensure_staff(
            p.subject, p.username, sorted(r.value for r in p.roles), tx.clock.now()
        )
        return staff

    @staticmethod
    def _is_supervisor(p: Principal) -> bool:
        return p.has(Role.FRAUD_SUPERVISOR)

    async def queue(
        self, p: Principal, priority: str | None = None, include_closed: bool = False
    ) -> list[dict[str, Any]]:
        async with self._uow() as tx:
            staff = await self._staff(tx, p)
            sees_all = self._is_supervisor(p) or p.has(Role.COMPLIANCE_OFFICER)
            statuses = [s.value for s in OPEN_ALERT]
            if include_closed:
                statuses += ["RESOLVED", "AUTO_CLOSED"]
            rows = await self.repo(tx).queue(
                None if sees_all else list(staff["queues"]), p.subject, statuses, priority, 200
            )
            out = []
            for a in rows:
                summary = await self.repo(tx).customer_summary(a["customer_id"])
                out.append(
                    {
                        **_j(a),
                        "customer_masked": mask_display_name(summary["display_name"])
                        if summary
                        else "—",
                        "reasons": [r.get("text") for r in a["reasons"]][:3],
                        "sla_state": _sla_state(a, tx.clock.now()),
                        # Money crosses the API as integer minor units plus currency.
                        "amount": {"amount_minor": int(a["amount_minor"]), "currency": "INR"},
                    }
                )
            return out

    async def assign(self, p: Principal, alert_id: UUID, to: str | None = None) -> dict[str, Any]:
        async with self._uow() as tx:
            await self._staff(tx, p)
            p.require(*ANALYSTS)
            target = to or p.subject
            if target != p.subject and not self._is_supervisor(p):
                raise Forbidden("only supervisors can assign alerts to others")
            repo = self.repo(tx)
            a = await repo.alert(alert_id, lock=True)
            if a is None or (
                not self._is_supervisor(p) and a["assigned_to"] not in (None, p.subject)
            ):
                raise NotFound("alert not found")
            check_alert(a["status"], AlertStatus.ASSIGNED)
            now = tx.clock.now()
            await repo.update_alert(
                alert_id,
                status=AlertStatus.ASSIGNED.value,
                assigned_to=target,
                picked_up_at=a["picked_up_at"] or now,
                updated_at=now,
            )
            case = await repo.case(a["case_id"], lock=True)
            if case["status"] == CaseStatus.OPEN.value or self._is_supervisor(p):
                await repo.update_case(
                    case["id"],
                    assignee_id=target,
                    status=CaseStatus.INVESTIGATING.value
                    if case["status"] == "OPEN"
                    else case["status"],
                    updated_at=now,
                )
            await self._event(
                tx, case["id"], "ASSIGNED", p, {"alert_id": str(alert_id), "assignee": target}
            )
            return {"alert_id": str(alert_id), "assigned_to": target, "case_id": str(case["id"])}

    async def _event(
        self,
        tx: Tx,
        case_id: UUID,
        type_: str,
        p: Principal,
        payload: dict[str, Any],
        *,
        before: dict[str, Any] | None = None,
    ) -> None:
        """UC10-AC6: every case action lands in the timeline AND the audit log."""
        now = tx.clock.now()
        await self.repo(tx).add_event(case_id, type_, p.subject, payload, now)
        await tx.audit.record(
            f"CASE_{type_}", "CASE", str(case_id), _staff_actor(p), before=before, after=payload
        )
        await tx.events.emit(
            Streams.CASES,
            "CaseActionTaken",
            {"case_id": str(case_id), "type": type_, "actor": p.subject, "payload": payload},
        )

    async def _case_for(
        self, tx: Tx, p: Principal, case_id: UUID, *, lock: bool = False
    ) -> dict[str, Any]:
        """Analysts see cases assigned to them or still unassigned in their queue."""
        await self._staff(tx, p)
        case = await self.repo(tx).case(case_id, lock=lock)
        if case is None:
            raise NotFound("case not found")
        if not (self._is_supervisor(p) or p.has(Role.COMPLIANCE_OFFICER)) and case[
            "assignee_id"
        ] not in (None, p.subject):
            raise NotFound("case not found")
        return dict(case)

    async def case_view(self, p: Principal, case_id: UUID) -> dict[str, Any]:
        async with self._uow() as tx:
            case = await self._case_for(tx, p, case_id)
            repo = self.repo(tx)
            summary = await repo.customer_summary(case["customer_id"])
            alerts = await repo.alerts_for_case(case_id)
            transfers = []
            for a in alerts:
                if a["transfer_id"]:
                    t = await self._transfers.repo(tx).get(a["transfer_id"])
                    if t:
                        payee = await repo.payee_of_transfer(a["transfer_id"])
                        rep = (
                            await repo.reputation(payee["account_number_hmac"], payee["bank_code"])
                            if payee
                            else None
                        )
                        transfers.append(
                            {
                                **await self._transfers.view(tx, t),
                                "payee": {
                                    "display_name": payee["display_name"],
                                    "last4": payee["last4"],
                                    "bank_code": payee["bank_code"],
                                    "name_check_result": payee["name_check_result"],
                                    "created_at": payee["created_at"].isoformat(),
                                    "reputation_reports": rep["confirmed_reports"] if rep else 0,
                                    "blocked": bool(rep and rep["blocked"]),
                                }
                                if payee
                                else None,
                                "risk_assessment_id": str(t["risk_assessment_id"])
                                if t["risk_assessment_id"]
                                else None,
                                "risk_reasons": t.get("risk_reasons") or [],
                            }
                        )
            return {
                "case": _j(case),
                "customer": {
                    "customer_id": str(case["customer_id"]),
                    "masked_name": mask_display_name(summary["display_name"]) if summary else "—",
                    "tier": summary and summary["tier"],
                    "city": summary and summary["city"],
                    "outgoing_frozen": bool(summary and summary["outgoing_frozen"]),
                },
                "alerts": [_j({**a, "source_event_id": None}) for a in alerts],
                "transfers": transfers,
                "actions": [_j(x) for x in await repo.actions(case_id)],
                "timeline": [_j(e) for e in await repo.events(case_id)],
            }

    async def note(self, p: Principal, case_id: UUID, text: str) -> None:
        async with self._uow() as tx:
            p.require(*ANALYSTS)
            await self._case_for(tx, p, case_id)
            await self._event(tx, case_id, "NOTE_ADDED", p, {"text": text[:2000]})

    async def action(
        self, p: Principal, case_id: UUID, action: str, params: dict[str, Any], key: str
    ) -> dict[str, Any]:
        if action not in ACTIONS:
            raise ValidationFailed(f"unknown action {action}")
        async with self._uow() as tx:
            p.require(*ANALYSTS)
            case = await self._case_for(tx, p, case_id, lock=True)
            repo = self.repo(tx)
            if (existing := await repo.action_by_key(case_id, key)) is not None:
                return dict(_j(existing))  # idempotent replay
            if case["status"] == CaseStatus.CLOSED.value:
                raise Conflict("case is closed")
            if action == "UNFREEZE" and not self._is_supervisor(p):
                raise Forbidden("only a supervisor can unfreeze")
            now = tx.clock.now()
            row = {
                "id": uuid7(),
                "case_id": case_id,
                "action": action,
                "params": params,
                "status": "EXECUTED",
                "maker_id": p.subject,
                "idempotency_key": key,
                "created_at": now,
                "executed_at": now,
            }
            if action == "REIMBURSE":
                amount = int(params.get("amount_minor", 0))
                if amount <= 0 or amount > case["amount_at_risk_minor"]:
                    raise ValidationFailed("reimbursement must be positive and ≤ amount at risk")
                row.update(status="PENDING_APPROVAL", executed_at=None)
                await repo.insert_action(row)
                await repo.insert_approval(
                    {
                        "id": uuid7(),
                        "kind": "REIMBURSE",
                        "case_id": case_id,
                        "action_id": row["id"],
                        "summary": f"Reimburse {Money(amount)} to the customer",
                        "payload": {"amount_minor": amount},
                        "maker_id": p.subject,
                        "status": "PENDING",
                        "created_at": now,
                    }
                )
                await self._event(
                    tx, case_id, "ACTION_REQUESTED", p, {"action": action, "params": params}
                )
                return dict(_j(row))
            await self._execute(tx, case, action, params, p.subject)
            await repo.insert_action(row)
            await self._event(
                tx, case_id, "ACTION_EXECUTED", p, {"action": action, "params": params}
            )
            return dict(_j(row))

    async def _execute(
        self, tx: Tx, case: dict[str, Any], action: str, params: dict[str, Any], actor: str
    ) -> None:
        repo = self.repo(tx)
        now = tx.clock.now()
        if action in ("RELEASE_PAYMENT", "REJECT_PAYMENT", "BLOCK_PAYEE"):
            try:
                tid = UUID(str(params.get("transfer_id")))
            except ValueError:
                raise ValidationFailed("params.transfer_id must be a transfer id") from None
            t = await self._transfers.repo(tx).get(tid)
            if t is None or t["customer_id"] != case["customer_id"]:
                raise NotFound("transfer not found for this case")
            if action == "RELEASE_PAYMENT":
                await self._transfers.release_held(tx, tid, actor)
            elif action == "REJECT_PAYMENT":
                await self._transfers.reject_held(tx, tid, actor)
            else:
                payee = await repo.payee_of_transfer(tid)
                if payee is None:
                    raise ValidationFailed("this transfer has no payee")
                reports = await repo.report_payee(
                    payee["account_number_hmac"], payee["bank_code"], now, True
                )
                await tx.events.emit(
                    Streams.CASES,
                    "PayeeReported",
                    {
                        "account_key": f"{payee['account_number_hmac']}:{payee['bank_code']}",
                        "reports": reports,
                        "blocked": True,
                    },
                )
        elif action in ("FREEZE", "UNFREEZE"):
            frozen = action == "FREEZE"
            await repo.set_frozen(
                case["customer_id"], frozen, "Fraud operations" if frozen else None, now
            )
        elif action == "REIMBURSE":
            amount = Money(int(params["amount_minor"]))
            accounts = await tx.accounts.list_accounts(case["customer_id"])
            if not accounts:
                raise NotFound("customer has no account")
            dst = accounts[0].ledger_account_id
            src = await tx.ledger.system_account(SystemAccount.FRAUD_WRITE_OFF)
            await self._ledger.post(
                tx,
                JournalDraft(
                    JournalType.REIMBURSEMENT,
                    (Posting(src, Direction.DR, amount), Posting(dst, Direction.CR, amount)),
                    "Fraud reimbursement",
                    actor,
                    channel="REFUND",
                    merchant="Aurora Bank fraud reimbursement",
                ),
            )
            await self._notifications.notify(
                tx,
                case["customer_id"],
                "REIMBURSED",
                "Money refunded",
                f"We've refunded {amount} to your account after our fraud investigation.",
                related=f"case:{case['id']}",
            )

    async def close(self, p: Principal, case_id: UUID, outcome: str, notes: str) -> dict[str, Any]:
        o = Outcome(outcome)
        async with self._uow() as tx:
            p.require(*ANALYSTS)
            case = await self._case_for(tx, p, case_id, lock=True)
            if case["status"] in (CaseStatus.CLOSED.value, CaseStatus.PENDING_APPROVAL.value):
                raise Conflict(f"case is {case['status']}")
            repo = self.repo(tx)
            now = tx.clock.now()
            if needs_close_approval(case["amount_at_risk_minor"]):
                # UC10-AC4: above ₹1,00,000 a different supervisor must approve the closure.
                await repo.update_case(
                    case_id,
                    status=CaseStatus.PENDING_APPROVAL.value,
                    outcome=o.value,
                    outcome_notes=notes[:2000],
                    closed_by=p.subject,
                    updated_at=now,
                )
                await repo.insert_approval(
                    {
                        "id": uuid7(),
                        "kind": "CASE_CLOSE",
                        "case_id": case_id,
                        "summary": f"Close case as {o.value} "
                        f"({Money(case['amount_at_risk_minor'])} at risk)",
                        "payload": {"outcome": o.value},
                        "maker_id": p.subject,
                        "status": "PENDING",
                        "created_at": now,
                    }
                )
                await self._event(tx, case_id, "CLOSE_REQUESTED", p, {"outcome": o.value})
                return {"case_id": str(case_id), "status": CaseStatus.PENDING_APPROVAL.value}
            await self._finalise(tx, case, o, notes, p.subject, None)
            await self._event(tx, case_id, "CLOSED", p, {"outcome": o.value})
            return {"case_id": str(case_id), "status": CaseStatus.CLOSED.value}

    async def _finalise(
        self,
        tx: Tx,
        case: dict[str, Any],
        o: Outcome,
        notes: str,
        closer: str,
        approver: str | None,
    ) -> None:
        repo = self.repo(tx)
        now = tx.clock.now()
        alerts = await repo.alerts_for_case(case["id"])
        transfers = [str(a["transfer_id"]) for a in alerts if a["transfer_id"]]
        payee_keys = []
        for tid in transfers:
            # UC10-AC5: case outcomes become training labels.
            await repo.upsert_label("TRANSFER", tid, o.value, "ANALYST", case["id"], now)
            payee = await repo.payee_of_transfer(UUID(tid))
            if payee and o is not Outcome.GENUINE:
                await repo.report_payee(
                    payee["account_number_hmac"], payee["bank_code"], now, False
                )
                payee_keys.append(f"{payee['account_number_hmac']}:{payee['bank_code']}")
        for a in alerts:
            if a["status"] in [s.value for s in OPEN_ALERT]:
                await repo.update_alert(
                    a["id"], status=AlertStatus.RESOLVED.value, resolved_at=now, updated_at=now
                )
                await tx.events.emit(Streams.ALERTS, "AlertResolved", {"alert_id": str(a["id"])})
        await repo.update_case(
            case["id"],
            status=CaseStatus.CLOSED.value,
            outcome=o.value,
            outcome_notes=notes[:2000],
            closed_by=closer,
            approved_by=approver,
            closed_at=now,
            updated_at=now,
        )
        await tx.events.emit(
            Streams.CASES,
            "CaseClosed",
            {
                "case_id": str(case["id"]),
                "customer_id": str(case["customer_id"]),
                "outcome": o.value,
                "transfer_ids": transfers,
                "payee_keys": payee_keys,
                "closed_at": now.isoformat(),
            },
            customer_id=str(case["customer_id"]),
        )

    # ----------------------------------------------------------- approvals
    async def approvals(self, p: Principal, status: str | None = "PENDING") -> list[dict[str, Any]]:
        async with self._uow() as tx:
            await self._staff(tx, p)
            return [_j(a) for a in await self.repo(tx).approvals(status)]

    async def decide(self, p: Principal, approval_id: UUID, approve: bool) -> dict[str, Any]:
        async with self._uow() as tx:
            await self._staff(tx, p)
            p.require(Role.FRAUD_SUPERVISOR)
            repo = self.repo(tx)
            a = await repo.approval(approval_id, lock=True)
            if a is None:
                raise NotFound("approval not found")
            if a["status"] != "PENDING":
                raise Conflict(f"already {a['status']}")
            ensure_maker_checker(a["maker_id"], p.subject)
            case = await repo.case(a["case_id"], lock=True)
            now = tx.clock.now()
            if a["kind"] == "CASE_CLOSE":
                if approve:
                    await self._finalise(
                        tx,
                        case,
                        Outcome(a["payload"]["outcome"]),
                        case["outcome_notes"] or "",
                        case["closed_by"],
                        p.subject,
                    )
                else:
                    await repo.update_case(
                        case["id"], status=CaseStatus.INVESTIGATING.value, updated_at=now
                    )
            elif a["kind"] == "REIMBURSE":
                if approve:
                    await self._execute(tx, case, "REIMBURSE", a["payload"], p.subject)
                await repo.update_action(
                    a["action_id"],
                    status="EXECUTED" if approve else "REJECTED",
                    checker_id=p.subject,
                    executed_at=now if approve else None,
                )
            await repo.decide_approval(
                approval_id, "APPROVED" if approve else "REJECTED", p.subject, now
            )
            await self._event(
                tx,
                case["id"],
                "APPROVAL_" + ("APPROVED" if approve else "REJECTED"),
                p,
                {"kind": a["kind"], "approval_id": str(approval_id)},
            )
            return {
                **_j(a),
                "status": "APPROVED" if approve else "REJECTED",
                "checker_id": p.subject,
            }

    async def reveal(self, p: Principal, customer_id: UUID, reason: str) -> dict[str, Any]:
        if len(reason.strip()) < 10:
            raise ValidationFailed("give a reason of at least 10 characters")
        async with self._uow() as tx:
            await self._staff(tx, p)
            repo = self.repo(tx)
            s = await repo.customer_summary(customer_id)
            if s is None:
                raise NotFound("customer not found")
            await tx.audit.record(
                "STAFF_PII_REVEAL",
                "CUSTOMER",
                str(customer_id),
                _staff_actor(p),
                reason=reason[:500],
            )
            return {
                "customer_id": str(customer_id),
                "display_name": s["display_name"],
                "email": repo.decrypt(s["email_enc"]),
                "phone": repo.decrypt(s["phone_enc"]),
            }

    async def overview(self, p: Principal) -> dict[str, Any]:
        async with self._uow() as tx:
            await self._staff(tx, p)
            data: dict[str, Any] = await self.repo(tx).overview(tx.clock.now())
        for prio in ("CRITICAL", "HIGH", "MEDIUM"):
            ALERTS_OPEN.labels(prio).set(data["open_alerts_by_priority"].get(prio, 0))
        return data

    # ----------------------------------------------------------------- SLAs
    async def check_slas(self) -> int:
        """UC10-AC3: breach → escalate to the supervisor queue + SlaBreached event."""
        n = 0
        async with self._uow() as tx:
            repo = self.repo(tx)
            now = tx.clock.now()
            for a in await repo.sla_breaches(now):
                kind = (
                    "pickup"
                    if (
                        a["picked_up_at"] is None
                        and a["escalated_at"] is None
                        and a["sla_pickup_due"] < now
                    )
                    else "resolve"
                )
                values: dict[str, Any] = {"queue": "supervisor", "updated_at": now}
                values["escalated_at" if kind == "pickup" else "resolve_breached_at"] = now
                if kind == "resolve":
                    values["escalated_at"] = a["escalated_at"] or now
                await repo.update_alert(a["id"], **values)
                await repo.add_event(
                    a["case_id"],
                    "SLA_BREACHED",
                    "system",
                    {"alert_id": str(a["id"]), "kind": kind},
                    now,
                )
                await tx.events.emit(
                    Streams.ALERTS,
                    "SlaBreached",
                    {"alert_id": str(a["id"]), "kind": kind, "priority": a["priority"]},
                    customer_id=str(a["customer_id"]),
                )
                SLA_BREACHES.labels(kind, a["priority"]).inc()
                n += 1
        return n


def _max_priority(a: str, b: str) -> str:
    order = ["MEDIUM", "HIGH", "CRITICAL"]
    return a if order.index(a) >= order.index(b) else b


def _sla_state(a: dict[str, Any], now: datetime) -> str:
    due = a["sla_resolve_due"] if a["picked_up_at"] else a["sla_pickup_due"]
    left = (due - now).total_seconds()
    total = (due - a["created_at"]).total_seconds() or 1
    if left < 0:
        return "BREACHED"
    return "AMBER" if left / total < 0.25 else "GREEN"
