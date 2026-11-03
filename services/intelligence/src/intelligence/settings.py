from __future__ import annotations

from functools import lru_cache

from pbip_common.settings import CommonSettings
from pydantic import SecretStr


class IntelSettings(CommonSettings):
    service_name: str = "intelligence"
    db_pool_size: int = 20
    catalogue_path: str = "data/products/catalogue.yaml"
    notice_version: str = "2026-10"
    reco_ttl_days: int = 7
    payments_core_url: str = "http://localhost:8001"
    # Assistant (Phase 7)
    llm_provider: str = "fake"
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "low"  # chat answers are short and latency-sensitive (UC08-AC5)
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = ""
    kb_embedder: str = "minilm"  # "minilm" (ONNX, production) or "hashing" (tests, offline)
    kb_dir: str = "data/kb"
    kb_cache_dir: str = ""
    evals_dir: str = "data/evals"


@lru_cache(maxsize=1)
def get_settings() -> IntelSettings:
    return IntelSettings()
