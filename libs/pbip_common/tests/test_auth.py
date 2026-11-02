import base64
import json
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm
from pbip_common.auth import JwksCache, JwtValidator, Role
from pbip_common.errors import Forbidden, Unauthorized

ISS = "http://kc/realms/aurora"
AUD = "pbip-services"


@pytest.fixture(scope="module")
def keypair() -> tuple[Any, dict[str, Any]]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update({"kid": "k1", "alg": "RS256", "use": "sig"})
    return key, jwk


@pytest.fixture
def validator(keypair: tuple[Any, dict[str, Any]]) -> JwtValidator:
    cache = JwksCache("http://unused")
    cache.set_keys({"keys": [keypair[1]]})
    return JwtValidator(cache, ISS, AUD)


def _token(key: Any, **over: Any) -> str:
    now = int(time.time())
    claims = {
        "iss": ISS,
        "aud": AUD,
        "sub": "u1",
        "iat": now,
        "exp": now + 300,
        "preferred_username": "asha.verma",
        "realm_access": {"roles": ["CUSTOMER", "offline_access"]},
    }
    claims.update(over)
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


def test_valid_token(validator: JwtValidator, keypair: tuple[Any, dict[str, Any]]) -> None:
    p = validator.validate(_token(keypair[0]))
    assert p.subject == "u1"
    assert p.roles == frozenset({Role.CUSTOMER})
    assert p.is_customer and not p.is_staff
    with pytest.raises(Forbidden):
        p.require(Role.FRAUD_SUPERVISOR)


def test_expired(validator: JwtValidator, keypair: tuple[Any, dict[str, Any]]) -> None:
    with pytest.raises(Unauthorized):
        validator.validate(_token(keypair[0], exp=int(time.time()) - 3600))


def test_wrong_audience(validator: JwtValidator, keypair: tuple[Any, dict[str, Any]]) -> None:
    with pytest.raises(Unauthorized):
        validator.validate(_token(keypair[0], aud="other"))


def test_wrong_issuer(validator: JwtValidator, keypair: tuple[Any, dict[str, Any]]) -> None:
    with pytest.raises(Unauthorized):
        validator.validate(_token(keypair[0], iss="http://evil"))


def test_alg_none_rejected(validator: JwtValidator) -> None:
    def b64(d: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")

    now = int(time.time())
    token = (
        b64({"alg": "none", "kid": "k1"})
        + "."
        + b64(
            {
                "iss": ISS,
                "aud": AUD,
                "sub": "u1",
                "iat": now,
                "exp": now + 60,
                "realm_access": {"roles": ["FRAUD_SUPERVISOR"]},
            }
        )
        + "."
    )
    with pytest.raises(Unauthorized):
        validator.validate(token)


def test_hs256_confusion_rejected(validator: JwtValidator) -> None:
    token = jwt.encode({"sub": "u1"}, "secret", algorithm="HS256", headers={"kid": "k1"})
    with pytest.raises(Unauthorized):
        validator.validate(token)


def test_tampered_signature(validator: JwtValidator, keypair: tuple[Any, dict[str, Any]]) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(Unauthorized):
        validator.validate(_token(other))


def test_jwks_ignores_encryption_keys(keypair: tuple[Any, dict[str, Any]]) -> None:
    enc = dict(keypair[1], kid="enc-1", alg="RSA-OAEP", use="enc")
    cache = JwksCache("http://unused")
    cache.set_keys({"keys": [enc, keypair[1]]})
    v = JwtValidator(cache, ISS, AUD)
    assert v.validate(_token(keypair[0])).subject == "u1"
