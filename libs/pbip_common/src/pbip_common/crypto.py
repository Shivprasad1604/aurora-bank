"""Envelope encryption (AES-256-GCM) and keyed hashing for PII.

Each value gets a fresh data key, encrypted under the master key (key provider = env for
this simulated bank; a KMS in production). Ciphertext format, base64url:
`v1.<wrapped_dek>.<nonce>.<ciphertext>`. HMAC-SHA256 gives deterministic lookup tokens
(e.g. `account_number_hmac`) without storing plaintext.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class EnvelopeCipher:
    """Encrypt/decrypt short PII strings with per-value data keys."""

    VERSION = "v1"

    def __init__(self, master_key: bytes) -> None:
        if len(master_key) != 32:
            raise ValueError("master key must be 32 bytes")
        self._kek = AESGCM(master_key)

    @classmethod
    def from_b64(cls, key_b64: str) -> EnvelopeCipher:
        return cls(base64.b64decode(key_b64))

    def encrypt(self, plaintext: str, aad: bytes = b"") -> str:
        dek = AESGCM.generate_key(bit_length=256)
        wrap_nonce = os.urandom(12)
        wrapped = wrap_nonce + self._kek.encrypt(wrap_nonce, dek, b"dek")
        nonce = os.urandom(12)
        ct = AESGCM(dek).encrypt(nonce, plaintext.encode(), aad)
        return ".".join([self.VERSION, _b64e(wrapped), _b64e(nonce), _b64e(ct)])

    def decrypt(self, token: str, aad: bytes = b"") -> str:
        version, wrapped_s, nonce_s, ct_s = token.split(".")
        if version != self.VERSION:
            raise ValueError("unsupported ciphertext version")
        wrapped = _b64d(wrapped_s)
        dek = self._kek.decrypt(wrapped[:12], wrapped[12:], b"dek")
        return AESGCM(dek).decrypt(_b64d(nonce_s), _b64d(ct_s), aad).decode()


def hmac_hex(key: bytes, value: str) -> str:
    """Deterministic keyed hash for lookups and pseudonymous ids."""
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
