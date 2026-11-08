from pathlib import Path

from risk_engine.seed import DEV_HMAC_KEY, _env_value


def test_hmac_key_comes_from_the_env_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("ENV=prod\nPBIP_HMAC_KEY=prod-key-123\nOTHER=x\n", "utf-8")
    assert _env_value(env, "PBIP_HMAC_KEY") == "prod-key-123"
    assert _env_value(env, "MISSING") is None


def test_missing_or_empty_env_file_falls_back_to_the_dev_key(tmp_path: Path) -> None:
    assert _env_value(tmp_path / "nope.env", "PBIP_HMAC_KEY") is None
    empty = tmp_path / ".env"
    empty.write_text("PBIP_HMAC_KEY=\n", "utf-8")
    assert (_env_value(empty, "PBIP_HMAC_KEY") or DEV_HMAC_KEY) == DEV_HMAC_KEY
