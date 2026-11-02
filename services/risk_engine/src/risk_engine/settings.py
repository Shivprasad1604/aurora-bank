from __future__ import annotations

from functools import lru_cache

from pbip_common.settings import CommonSettings


class RiskSettings(CommonSettings):
    service_name: str = "risk_engine"
    db_pool_size: int = 20
    ruleset_cache_seconds: float = 10.0
    mlflow_tracking_uri: str = "http://localhost:5000"
    model_dir: str = "ml/fraud/artifacts"


@lru_cache(maxsize=1)
def get_settings() -> RiskSettings:
    return RiskSettings()
