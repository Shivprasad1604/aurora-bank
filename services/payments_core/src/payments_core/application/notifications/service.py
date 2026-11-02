"""In-app notification centre + mock email (Mailpit)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from pbip_common.errors import NotFound

from payments_core.domain.gateways import Mailer
from payments_core.domain.shared.tx import Tx
from payments_core.domain.transfers.ports import NotificationsRepository


class NotificationsService:
    def __init__(self, mailer: Mailer) -> None:
        self._mailer = mailer

    @staticmethod
    def repo(tx: Tx) -> NotificationsRepository:
        r: NotificationsRepository = tx.repo("notifications")
        return r

    async def notify(
        self,
        tx: Tx,
        customer_id: UUID,
        type_: str,
        title: str,
        body: str,
        *,
        related: str | None = None,
        email: bool = True,
        in_app: bool = True,
    ) -> None:
        """Record in-app now; send email after commit (never for a rolled-back change)."""
        if in_app:
            await self.repo(tx).insert(customer_id, type_, title, body, related, tx.clock.now())
        if email:
            address = await self.repo(tx).contact_email(customer_id)
            if address:
                mailer = self._mailer

                async def send() -> None:
                    await mailer.send(address, f"Aurora Bank: {title}", body)

                tx.after_commit(send)

    async def list(self, tx: Tx, customer_id: UUID, limit: int = 50) -> list[dict[str, Any]]:
        return await self.repo(tx).list_recent(customer_id, limit)

    async def mark_read(self, tx: Tx, customer_id: UUID, notification_id: UUID) -> None:
        if not await self.repo(tx).mark_read(customer_id, notification_id, tx.clock.now()):
            raise NotFound("notification not found")
