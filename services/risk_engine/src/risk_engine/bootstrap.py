"""Composition root for risk_engine."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import redis.asyncio as aioredis
import structlog
from pbip_common.auth import JwksCache, JwtValidator
from pbip_common.clock import Clock, SystemClock
from pbip_features import RedisStore
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from risk_engine.application.governance import GovernanceService
from risk_engine.application.scoring import ScoringService
from risk_engine.domain.ports import ModelScorer
from risk_engine.infrastructure.governance_repository import SqlGovernanceStore
from risk_engine.infrastructure.model_registry import ModelLoader
from risk_engine.infrastructure.models import LoadedModels
from risk_engine.infrastructure.repositories import SqlAssessmentRepository, SqlRulesSource
from risk_engine.settings import RiskSettings

log = structlog.get_logger(__name__)


@dataclass
class Container:
    settings: RiskSettings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    clock: Clock
    redis: Any
    validator: JwtValidator
    store: RedisStore
    rules: SqlRulesSource
    scoring: ScoringService
    governance: GovernanceService
    gov_store: SqlGovernanceStore
    models: LoadedModels
    extras: dict[str, Any] = field(default_factory=dict)

    async def close(self) -> None:
        await self.redis.aclose()
        await self.engine.dispose()


def build_container(
    settings: RiskSettings,
    *,
    clock: Clock | None = None,
    engine: AsyncEngine | None = None,
    redis: Any = None,
    validator: JwtValidator | None = None,
    models: ModelScorer | None = None,
    loader: Any = None,
) -> Container:
    clock = clock or SystemClock()
    engine = engine or create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=20,
        pool_pre_ping=True,
        connect_args={"server_settings": {"application_name": "risk_engine", "timezone": "UTC"}},
    )
    sm = async_sessionmaker(engine, expire_on_commit=False)
    redis = redis or aioredis.from_url(settings.redis_url)
    store = RedisStore(redis)
    rules = SqlRulesSource(sm, settings.ruleset_cache_seconds)
    validator = validator or JwtValidator(
        JwksCache(settings.oidc_jwks_url), settings.oidc_issuer, settings.oidc_audience
    )
    holder = LoadedModels()
    scoring = ScoringService(
        store, rules, SqlAssessmentRepository(sm, clock), clock, models or holder
    )
    gov_store = SqlGovernanceStore(sm)
    governance = GovernanceService(
        gov_store,
        rules,
        clock,
        loader or ModelLoader(settings.mlflow_tracking_uri, Path(settings.model_dir)),
        holder,
    )
    return Container(
        settings,
        engine,
        sm,
        clock,
        redis,
        validator,
        store,
        rules,
        scoring,
        governance,
        gov_store,
        holder,
    )


async def poll_models(c: Container, every_s: float = 15.0) -> None:
    """Every process picks up promotions/challengers within seconds (hot reload)."""
    while True:
        try:
            await c.governance.reload()
        except Exception:
            log.exception("model_reload_failed")
        await asyncio.sleep(every_s)
