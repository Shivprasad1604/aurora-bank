"""Payee use cases (SPEC UC-05): name check, add → OTP → COOLING, delete, activation."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.auth import Principal
from pbip_common.crypto import EnvelopeCipher, hmac_hex
from pbip_common.errors import NotFound
from pbip_common.events import Streams
from pbip_common.ids import uuid7
from prometheus_client import Counter

from payments_core.application.accounts.service import AccountsService
from payments_core.application.auth_challenges.service import ChallengeService, OtpFailure
from payments_core.application.notifications.service import NotificationsService
from payments_core.domain.errors import (
    AccountNotFoundAtBank,
    CloseMatchConfirmationRequired,
    NameCheckLimit,
    NoMatchAcknowledgementRequired,
    PayeeDuplicate,
    PayeeLimitReached,
    SameAccount,
)
from payments_core.domain.gateways import NetworkGateway
from payments_core.domain.payees.model import (
    AURORA_BANK_CODE,
    COOLING_PERIOD,
    MAX_ACTIVE_PAYEES,
    NameCheckResult,
    PayeeStatus,
    PayeeView,
    effective_status,
    mask_name,
    name_check,
)
from payments_core.domain.payees.ports import PayeesRepository
from payments_core.domain.shared.actor import ActorInfo
from payments_core.domain.shared.tx import Tx, UnitOfWork

NAME_CHECKS = Counter("payee_name_checks_total", "Name checks", ["result"])
NAME_CHECK_LIMIT_PER_HOUR = 20

__all__ = ["NameCheckOutcome", "PayeeView", "PayeesService"]


@dataclass(frozen=True, slots=True)
class NameCheckOutcome:
    result: NameCheckResult
    score: int
    matched_name_masked: str | None
    warning: str | None
    holder_name: str | None = None
    internal_account_id: UUID | None = None
    internal_customer_id: UUID | None = None


WARNINGS = {
    NameCheckResult.CLOSE_MATCH: "The name is similar but not an exact match. Check it is the "
    "person you intend to pay.",
    NameCheckResult.NO_MATCH: "The name doesn't match the account. Fraudsters often ask people to "
    "pay a 'safe account' or a different name. Only continue if you "
    "are sure — money sent to a fraudster may not be recoverable.",
}


class PayeesService:
    def __init__(
        self,
        uow: UnitOfWork,
        accounts: AccountsService,
        challenges: ChallengeService,
        notifications: NotificationsService,
        network: NetworkGateway,
        redis: Any,
        cipher: EnvelopeCipher,
        hmac_key: bytes,
    ) -> None:
        self._uow = uow
        self._accounts = accounts
        self._challenges = challenges
        self._notifications = notifications
        self._network = network
        self._redis = redis
        self._cipher = cipher
        self._hmac_key = hmac_key

    @staticmethod
    def repo(tx: Tx) -> PayeesRepository:
        r: PayeesRepository = tx.repo("payees")
        return r

    def account_hmac(self, account_number: str) -> str:
        return hmac_hex(self._hmac_key, f"acct:{account_number}")

    async def _rate_limit(self, customer_id: UUID, now: datetime) -> None:
        """UC05-AC5: at most 20 name checks per customer per hour (enforced in the service too,
        so direct API calls cannot bypass the BFF limit)."""
        key = f"namecheck:{customer_id}:{now.strftime('%Y%m%d%H')}"
        count = int(await self._redis.incr(key))
        if count == 1:
            await self._redis.expire(key, 3700)
        if count > NAME_CHECK_LIMIT_PER_HOUR:
            raise NameCheckLimit()

    async def _lookup(
        self, tx: Tx, display_name: str, account_number: str, bank_code: str
    ) -> NameCheckOutcome:
        internal: tuple[UUID, UUID, str] | None = None
        if bank_code == AURORA_BANK_CODE:
            internal = await self.repo(tx).lookup_internal(self.account_hmac(account_number))
            holder = internal[2] if internal else None
        else:
            holder = await self._network.name_lookup(bank_code, account_number)
        result, score = name_check(display_name, holder)
        NAME_CHECKS.labels(result.value).inc()
        shown = mask_name(holder) if holder and result is NameCheckResult.CLOSE_MATCH else None
        return NameCheckOutcome(
            result,
            score,
            shown,
            WARNINGS.get(result),
            holder,
            internal[0] if internal else None,
            internal[1] if internal else None,
        )

    async def name_check(
        self, principal: Principal, display_name: str, account_number: str, bank_code: str
    ) -> NameCheckOutcome:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            await self._rate_limit(customer.customer_id, tx.clock.now())
            return await self._lookup(tx, display_name, account_number, bank_code)

    async def start_add(
        self,
        tx: Tx,
        principal: Principal,
        display_name: str,
        account_number: str,
        bank_code: str,
        no_match_acknowledged: bool,
        close_match_confirmed: bool,
    ) -> dict[str, Any]:
        customer = await self._accounts.resolve_customer(tx, principal)
        now = tx.clock.now()
        await self._rate_limit(customer.customer_id, now)
        repo = self.repo(tx)
        acct_hmac = self.account_hmac(account_number)
        existing = await repo.find_existing(customer.customer_id, acct_hmac, bank_code)
        if existing is not None and existing.status is PayeeStatus.PENDING:
            # An abandoned add (OTP never entered) must not block a fresh attempt.
            await repo.set_status(UUID(existing.id), PayeeStatus.DELETED.value, now)
        elif existing is not None:
            raise PayeeDuplicate()
        if await repo.count_usable(customer.customer_id) >= MAX_ACTIVE_PAYEES:
            raise PayeeLimitReached()
        check = await self._lookup(tx, display_name, account_number, bank_code)
        if check.result is NameCheckResult.NOT_FOUND:
            raise AccountNotFoundAtBank()
        if check.internal_customer_id == customer.customer_id:
            raise SameAccount("This is your own account — use 'between my accounts' instead.")
        if check.result is NameCheckResult.NO_MATCH and not no_match_acknowledged:
            raise NoMatchAcknowledgementRequired(warning=WARNINGS[NameCheckResult.NO_MATCH])
        if check.result is NameCheckResult.CLOSE_MATCH and not close_match_confirmed:
            raise CloseMatchConfirmationRequired(matched_name_masked=check.matched_name_masked)
        payee_id = uuid7()
        await repo.insert(
            {
                "id": payee_id,
                "customer_id": customer.customer_id,
                "display_name": display_name.strip(),
                "account_number_enc": self._cipher.encrypt(account_number, aad=b"payee"),
                "account_number_hmac": acct_hmac,
                "last4": account_number[-4:],
                "bank_code": bank_code,
                "is_internal": check.internal_account_id is not None,
                "internal_account_id": check.internal_account_id,
                "name_check_result": check.result.value,
                "name_check_score": check.score,
                "matched_name_masked": check.matched_name_masked,
                "no_match_acknowledged": check.result is NameCheckResult.NO_MATCH,
                "status": PayeeStatus.PENDING.value,
                "created_at": now,
                "updated_at": now,
                "version": 0,
            }
        )
        ch = await self._challenges.issue(
            tx,
            customer.customer_id,
            "PAYEE_ADD",
            payee_id,
            0,
            payee_id,
            f" (payee ending {account_number[-4:]})",
        )
        return {
            "payee_id": str(payee_id),
            "name_check": {
                "result": check.result.value,
                "score": check.score,
                "matched_name_masked": check.matched_name_masked,
                "warning": check.warning,
            },
            "challenge_expires_at": ch.expires_at.isoformat(),
        }

    async def confirm(
        self, tx: Tx, principal: Principal, request_actor: ActorInfo, payee_id: UUID, code: str
    ) -> PayeeView:
        """Raises OtpFailure after saving attempts; the caller commits, then surfaces the error."""
        customer = await self._accounts.resolve_customer(tx, principal)
        repo = self.repo(tx)
        payee = await repo.get(customer.customer_id, payee_id, for_update=True)
        if payee is None or payee.status is PayeeStatus.DELETED:
            raise NotFound("payee not found")
        if payee.status is not PayeeStatus.PENDING:
            return payee  # already confirmed: idempotent
        ch = await tx.repo("challenges").latest_for_subject(payee_id)
        if ch is None:
            raise NotFound("challenge not found")
        try:
            await self._challenges.verify(
                tx, ch.id, code, "PAYEE_ADD", payee_id, 0, payee_id, customer.customer_id
            )
        except OtpFailure as failure:
            if failure.exhausted:
                await repo.set_status(payee_id, PayeeStatus.DELETED.value, tx.clock.now())
            raise
        now = tx.clock.now()
        cooling_until = now + COOLING_PERIOD
        await repo.set_status(payee_id, PayeeStatus.COOLING.value, now, cooling_until=cooling_until)
        after = {
            "display_name": payee.display_name,
            "last4": payee.last4,
            "bank_code": payee.bank_code,
            "name_check_result": payee.name_check_result,
            "no_match_acknowledged": payee.no_match_acknowledged,
            "status": "COOLING",
            "cooling_until": cooling_until.isoformat(),
        }
        await tx.audit.record(
            "PAYEE_ADDED", "PAYEE", str(payee_id), request_actor, before=None, after=after
        )
        await tx.events.emit(
            Streams.PAYEES,
            "PayeeAdded",
            {
                "payee_id": str(payee_id),
                "customer_id": str(customer.customer_id),
                "account_number_hmac": payee.account_number_hmac,
                "bank_code": payee.bank_code,
                "is_internal": payee.is_internal,
                "name_check_result": payee.name_check_result,
                "device_id": request_actor.device_id,
                "created_at": now.isoformat(),
            },
            customer_id=str(customer.customer_id),
        )
        await self._notifications.notify(
            tx,
            customer.customer_id,
            "PAYEE_ADDED",
            "New payee added",
            f"{payee.display_name} (account ending {payee.last4}) was added. For your safety you "
            "can send up to ₹50,000 to them in the next 24 hours. Not you? Freeze payments in the "
            "Security centre.",
            related=f"payee:{payee_id}",
        )
        updated = await repo.get(customer.customer_id, payee_id)
        assert updated is not None
        return updated

    async def resend_otp(self, principal: Principal, payee_id: UUID) -> datetime:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            payee = await self.repo(tx).get(customer.customer_id, payee_id)
            if payee is None or payee.status is not PayeeStatus.PENDING:
                raise NotFound("payee not found")
            ch = await tx.repo("challenges").latest_for_subject(payee_id)
            if ch is None:
                raise NotFound("challenge not found")
            return await self._challenges.resend(
                tx, ch.id, customer.customer_id, f" (payee ending {payee.last4})"
            )

    async def delete(self, principal: Principal, actor: ActorInfo, payee_id: UUID) -> None:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            repo = self.repo(tx)
            payee = await repo.get(customer.customer_id, payee_id, for_update=True)
            if payee is None or payee.status in (PayeeStatus.DELETED, PayeeStatus.PENDING):
                raise NotFound("payee not found")
            await repo.set_status(payee_id, PayeeStatus.DELETED.value, tx.clock.now())
            await tx.audit.record(
                "PAYEE_DELETED",
                "PAYEE",
                str(payee_id),
                actor,
                before={
                    "status": payee.status.value,
                    "last4": payee.last4,
                    "bank_code": payee.bank_code,
                },
                after={"status": "DELETED"},
            )
            await tx.events.emit(
                Streams.PAYEES,
                "PayeeDeleted",
                {"payee_id": str(payee_id), "customer_id": str(customer.customer_id)},
                customer_id=str(customer.customer_id),
            )

    async def list(self, principal: Principal) -> list[PayeeView]:
        async with self._uow() as tx:
            customer = await self._accounts.resolve_customer(tx, principal)
            now = tx.clock.now()
            return [
                _with_effective(p, now)
                for p in await self.repo(tx).list_usable(customer.customer_id)
            ]

    async def get_usable(self, tx: Tx, customer_id: UUID, payee_id: UUID) -> PayeeView:
        """For transfers: the payee must belong to the customer and be COOLING or ACTIVE."""
        payee = await self.repo(tx).get(customer_id, payee_id)
        if payee is None or payee.status in (PayeeStatus.DELETED, PayeeStatus.PENDING):
            raise NotFound("payee not found")
        return _with_effective(payee, tx.clock.now())

    async def account_number(self, tx: Tx, payee_id: UUID) -> str:
        return await self.repo(tx).account_number(payee_id)

    async def activate_due(self) -> int:
        """Scheduler job: COOLING → ACTIVE after 24 h, publishing PayeeActivated."""
        n = 0
        async with self._uow() as tx:
            now = tx.clock.now()
            for p in await self.repo(tx).due_for_activation(now, 500):
                await self.repo(tx).set_status(UUID(p.id), PayeeStatus.ACTIVE.value, now)
                await tx.events.emit(
                    Streams.PAYEES,
                    "PayeeActivated",
                    {"payee_id": p.id, "customer_id": p.customer_id},
                    customer_id=p.customer_id,
                )
                n += 1
        return n


def _with_effective(p: PayeeView, now: datetime) -> PayeeView:
    status = effective_status(p.status.value, p.cooling_until, now)
    return p if status is p.status else replace(p, status=status)
