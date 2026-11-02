"""Customer and account creation (seed loader, tests, future onboarding)."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pbip_common.crypto import EnvelopeCipher, hmac_hex
from pbip_common.ids import uuid7

from payments_core.infrastructure import tables as t
from payments_core.infrastructure.db import SqlTx


class SqlOnboardingRepository:
    def __init__(self, tx: SqlTx) -> None:
        self._s = tx.session
        self._clock = tx.clock
        settings = tx.context["settings"]
        self._cipher: EnvelopeCipher = tx.context["cipher"]
        self._hmac_key = settings.hmac_key.get_secret_value().encode()

    def account_hmac(self, account_number: str) -> str:
        return hmac_hex(self._hmac_key, f"acct:{account_number}")

    async def create_customer(
        self,
        customer_id: UUID,
        keycloak_sub: str,
        display_name: str,
        tier: str = "STANDARD",
        *,
        dob: date | None = None,
        age_band: str | None = None,
        city: str | None = None,
        city_tier: int | None = None,
        employment_type: str | None = None,
        income_band: str | None = None,
        email: str | None = None,
        phone: str | None = None,
    ) -> None:
        now = self._clock.now()
        await self._s.execute(
            t.customers_ref.insert().values(
                customer_id=customer_id,
                keycloak_sub=keycloak_sub,
                display_name=display_name,
                tier=tier,
                outgoing_frozen=False,
                created_at=now,
                updated_at=now,
                version=0,
            )
        )
        await self._s.execute(
            t.customer_profile.insert().values(
                customer_id=customer_id,
                dob=dob,
                age_band=age_band,
                city=city,
                city_tier=city_tier,
                employment_type=employment_type,
                income_band=income_band,
                email_enc=self._cipher.encrypt(email) if email else None,
                phone_enc=self._cipher.encrypt(phone) if phone else None,
                email_hmac=hmac_hex(self._hmac_key, f"email:{email.lower()}") if email else None,
                phone_hmac=hmac_hex(self._hmac_key, f"phone:{phone}") if phone else None,
                created_at=now,
                updated_at=now,
            )
        )

    async def create_account(
        self,
        account_id: UUID,
        customer_id: UUID,
        account_number: str,
        type_: str,
        opened_at: datetime,
        nickname: str | None = None,
    ) -> UUID:
        """Create the account, its customer ledger account and a zero balance row."""
        now = self._clock.now()
        await self._s.execute(
            t.accounts.insert().values(
                id=account_id,
                customer_id=customer_id,
                account_number_enc=self._cipher.encrypt(account_number, aad=b"account"),
                account_number_hmac=self.account_hmac(account_number),
                last4=account_number[-4:],
                type=type_,
                currency="INR",
                status="ACTIVE",
                opened_at=opened_at,
                nickname=nickname,
                created_at=now,
                updated_at=now,
                version=0,
            )
        )
        ledger_id = uuid7()
        await self._s.execute(
            t.ledger_accounts.insert().values(
                id=ledger_id,
                kind="CUSTOMER",
                account_id=account_id,
                currency="INR",
                created_at=now,
            )
        )
        await self._s.execute(
            t.balances.insert().values(
                ledger_account_id=ledger_id,
                ledger_minor=0,
                available_minor=0,
                allow_negative=False,
                version=0,
                updated_at=now,
            )
        )
        return ledger_id


SqlTx.register("onboarding", SqlOnboardingRepository)
