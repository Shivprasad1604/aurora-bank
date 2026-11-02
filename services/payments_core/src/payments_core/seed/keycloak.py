"""Create Keycloak users with password + TOTP via the admin partial-import API (dev only)."""

from __future__ import annotations

import base64
import json
import secrets
import string
from dataclasses import dataclass
from typing import Any

import httpx

STAFF = [
    ("ana.analyst", "Ana", "Analyst", ["FRAUD_ANALYST"]),
    ("sam.supervisor", "Sam", "Supervisor", ["FRAUD_SUPERVISOR"]),
    ("dev.data", "Dev", "Data", ["DATA_ANALYST"]),
    ("carl.compliance", "Carl", "Compliance", ["COMPLIANCE_OFFICER"]),
    ("sara.supervisor", "Sara", "Supervisor", ["FRAUD_SUPERVISOR"]),
    ("alex.analyst", "Alex", "Analyst", ["FRAUD_ANALYST"]),
]


@dataclass(frozen=True)
class SeedUser:
    id: str
    username: str
    first_name: str
    last_name: str
    roles: list[str]
    password: str
    totp_secret: str  # raw value as stored by Keycloak; authenticator key = its UTF-8 bytes

    @property
    def totp_base32(self) -> str:
        return base64.b32encode(self.totp_secret.encode()).decode().rstrip("=")

    def representation(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "username": self.username,
            "firstName": self.first_name,
            "lastName": self.last_name,
            "email": f"{self.username}@example.com",
            "emailVerified": True,
            "enabled": True,
            "realmRoles": self.roles,
            "requiredActions": [],
            "credentials": [
                {"type": "password", "value": self.password, "temporary": False},
                {
                    "type": "otp",
                    "userLabel": "Aurora dev authenticator",
                    "secretData": json.dumps({"value": self.totp_secret}),
                    "credentialData": json.dumps(
                        {
                            "subType": "totp",
                            "digits": 6,
                            "counter": 0,
                            "period": 30,
                            "algorithm": "HmacSHA1",
                        }
                    ),
                },
            ],
        }


def strong_password(rng: secrets.SystemRandom | None = None) -> str:
    """≥ 12 chars with upper, lower, digit and symbol (meets the realm policy)."""
    r = rng or secrets.SystemRandom()
    alphabet = string.ascii_letters + string.digits
    core = "".join(r.choice(alphabet) for _ in range(14))
    return f"Au{core}!{r.randint(10, 99)}"


def totp_secret() -> str:
    return secrets.token_hex(10)


class KeycloakAdmin:
    def __init__(self, base_url: str, admin_user: str, admin_password: str, realm: str = "aurora"):
        self._base = base_url.rstrip("/")
        self._realm = realm
        self._client = httpx.Client(timeout=120)
        resp = self._client.post(
            f"{self._base}/realms/master/protocol/openid-connect/token",
            data={
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": admin_user,
                "password": admin_password,
            },
        )
        resp.raise_for_status()
        self._token = resp.json()["access_token"]

    def _h(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    def import_users(self, users: list[SeedUser], batch: int = 50) -> None:
        for i in range(0, len(users), batch):
            chunk = users[i : i + batch]
            resp = self._client.post(
                f"{self._base}/admin/realms/{self._realm}/partialImport",
                headers=self._h(),
                json={
                    "ifResourceExists": "OVERWRITE",
                    "users": [u.representation() for u in chunk],
                },
            )
            resp.raise_for_status()

    def grant_event_viewer(self, client_id: str = "pbip-workers") -> None:
        """Let the workers' service account read login events (LoginFailed / PasswordChanged)."""
        h = self._h()
        base = f"{self._base}/admin/realms/{self._realm}"
        clients = self._client.get(
            f"{base}/clients", params={"clientId": client_id}, headers=h
        ).json()
        sa = self._client.get(
            f"{base}/clients/{clients[0]['id']}/service-account-user", headers=h
        ).json()
        rm = self._client.get(
            f"{base}/clients", params={"clientId": "realm-management"}, headers=h
        ).json()[0]
        roles = [
            self._client.get(f"{base}/clients/{rm['id']}/roles/{name}", headers=h).json()
            for name in ("view-events", "view-users")
        ]
        self._client.post(
            f"{base}/users/{sa['id']}/role-mappings/clients/{rm['id']}", headers=h, json=roles
        ).raise_for_status()
