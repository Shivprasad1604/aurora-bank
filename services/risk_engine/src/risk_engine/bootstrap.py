"""Composition root for risk_engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import redis.asyncio as aioredis
from pbip_common.auth import JwksCache, JwtValidator
from pbip_common.clock import Clock, SystemClock
from pbip_features import RedisStore
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from risk_engine.application.scoring import ScoringService
from risk_engine.domain.ports import ModelScorer
from risk_engine.infrastructure.repositories import SqlAssessmentRepository, SqlRulesSource
from risk_engine.settings import RiskSettings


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
    scoring = ScoringService(store, rules, SqlAssessmentRepository(sm, clock), clock, models)
    return Container(settings, engine, sm, clock, redis, validator, store, rules, scoring)
