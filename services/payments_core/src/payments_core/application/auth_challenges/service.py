"""OTP challenges: issue (email + dev inbox), verify (attempt counting), resend."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pbip_common.errors import DomainError, NotFound
from pbip_common.ids import uuid7

from payments_core.application.notifications.service import NotificationsService
from payments_core.domain import otp
from payments_core.domain.gateways import DevOtpInbox
from payments_core.domain.shared.tx import Tx
from payments_core.domain.transfers.ports import ChallengesRepository

__all__ = ["ChallengeService", "OtpFailure"]

PURPOSE_TEXT = {"TRANSFER_CONFIRM": "confirm your payment", "PAYEE_ADD": "add a new payee"}


class OtpFailure(Exception):
    """Carries an OTP error out of a transaction that must still commit the attempt count."""

    def __init__(self, error: DomainError, exhausted: bool) -> None:
        super().__init__(error.code)
        self.error = error
        self.exhausted = exhausted


class ChallengeService:
    def __init__(
        self, pepper: bytes, notifications: NotificationsService, dev_inbox: DevOtpInbox
    ) -> None:
        self._pepper = pepper
        self._notifications = notifications
        self._inbox = dev_inbox

    @staticmethod
    def _repo(tx: Tx) -> ChallengesRepository:
        r: ChallengesRepository = tx.repo("challenges")
        return r

    async def _deliver(
        self, tx: Tx, customer_id: UUID, purpose: str, code: str, detail: str
    ) -> None:
        # The code is only ever in the email body and the dev inbox — never logged or stored.
        await self._notifications.notify(
            tx,
            customer_id,
            "OTP",
            "Your one-time passcode",
            f"Use {code} to {PURPOSE_TEXT[purpose]}{detail}. It expires in 5 minutes. "
            "Aurora Bank will never ask you to share this code.",
            in_app=False,
        )
        inbox = self._inbox

        async def put() -> None:
            await inbox.put(str(customer_id), purpose, code)

        tx.after_commit(put)

    async def issue(
        self,
        tx: Tx,
        customer_id: UUID,
        purpose: str,
        subject_id: UUID,
        amount_minor: int,
        payee_id: UUID | None,
        detail: str = "",
    ) -> otp.Challenge:
        now = tx.clock.now()
        code = otp.generate_code()
        cid = uuid7()
        ch = otp.Challenge(
            cid,
            customer_id,
            purpose,
            subject_id,
            otp.binding_hash(purpose, subject_id, amount_minor, payee_id, customer_id),
            otp.code_hash(self._pepper, cid, code),
            0,
            otp.MAX_ATTEMPTS,
            0,
            now,
            now + otp.OTP_TTL,
            None,
        )
        await self._repo(tx).insert(ch)
        await self._deliver(tx, customer_id, purpose, code, detail)
        return ch

    async def verify(
        self,
        tx: Tx,
        challenge_id: UUID,
        code: str,
        purpose: str,
        subject_id: UUID,
        amount_minor: int,
        payee_id: UUID | None,
        customer_id: UUID,
    ) -> None:
        """Verify under a row lock. On failure the attempt count is saved and OtpFailure raised;
        callers must let the transaction commit before surfacing the error."""
        repo = self._repo(tx)
        ch = await repo.get(challenge_id, for_update=True)
        if ch is None or ch.customer_id != customer_id or ch.subject_id != subject_id:
            raise NotFound("challenge not found")
        expected = otp.binding_hash(purpose, subject_id, amount_minor, payee_id, customer_id)
        try:
            otp.verify(ch, self._pepper, code, expected, tx.clock.now())
        except DomainError as err:
            await repo.save(ch)
            raise OtpFailure(err, ch.attempts >= ch.max_attempts) from None
        await repo.save(ch)

    async def resend(
        self, tx: Tx, challenge_id: UUID, customer_id: UUID, detail: str = ""
    ) -> datetime:
        repo = self._repo(tx)
        ch = await repo.get(challenge_id, for_update=True)
        if ch is None or ch.customer_id != customer_id:
            raise NotFound("challenge not found")
        now = tx.clock.now()
        otp.check_resend(ch, now)
        code = otp.generate_code()
        ch.code_hash = otp.code_hash(self._pepper, ch.id, code)
        ch.resend_count += 1
        ch.last_sent_at = now
        ch.expires_at = now + otp.OTP_TTL
        await repo.save(ch)
        await self._deliver(tx, customer_id, ch.purpose, code, detail)
        return ch.expires_at
