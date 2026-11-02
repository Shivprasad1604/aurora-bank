"""Print the current TOTP code for a seeded user: `python -m payments_core.seed.totp asha.verma`."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import struct
import sys
import time
from pathlib import Path


def totp(base32_secret: str, at: float | None = None, step: int = 30, digits: int = 6) -> str:
    key = base64.b32decode(base32_secret + "=" * (-len(base32_secret) % 8))
    counter = int((at if at is not None else time.time()) // step)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return f"{code:0{digits}d}"


def main() -> int:
    users = json.loads(Path("infra/keycloak/dev-credentials.json").read_text(encoding="utf-8"))
    name = sys.argv[1]
    user = next((u for u in users if u["username"] == name), None)
    if user is None:
        sys.stderr.write(f"unknown user {name}\n")
        return 1
    sys.stdout.write(totp(user["totp_base32"]) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
