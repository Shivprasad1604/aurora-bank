"""Composition root for intelligence."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import redis.asyncio as aioredis
from pbip_common.auth import JwksCache, JwtValidator
from pbip_common.clock import Clock, SystemClock
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from intelligence.application.analytics import AnalyticsService
from intelligence.application.service import IntelService
from intelligence.infrastructure.repo import IntelStore
from intelligence.settings import IntelSettings


@dataclass
class Container:
    settings: IntelSettings
    engine: AsyncEngine
    sessionmaker: async_sessionmaker[AsyncSession]
    clock: Clock
    redis: Any
    validator: JwtValidator
    store: IntelStore
    intel: IntelService
    analytics: AnalyticsService

    async def close(self) -> None:
        await self.redis.aclose()
        await self.engine.dispose()


def build_container(
    settings: IntelSettings,
    *,
    clock: Clock | None = None,
    engine: AsyncEngine | None = None,
    redis: Any = None,
    validator: JwtValidator | None = None,
) -> Container:
    clock = clock or SystemClock()
    engine = engine or create_async_engine(
        settings.database_url,
        pool_size=settings.db_pool_size,
        max_overflow=20,
        pool_pre_ping=True,
        connect_args={"server_settings": {"application_name": "intelligence", "timezone": "UTC"}},
    )
    sm = async_sessionmaker(engine, expire_on_commit=False)
    redis = redis or aioredis.from_url(settings.redis_url)
    validator = validator or JwtValidator(
        JwksCache(settings.oidc_jwks_url), settings.oidc_issuer, settings.oidc_audience
    )
    store = IntelStore(sm, clock)
    intel = IntelService(
        store,
        redis,
        clock,
        settings.hmac_key.get_secret_value().encode(),
        settings.notice_version,
        settings.reco_ttl_days,
    )
    return Container(
        settings,
        engine,
        sm,
        clock,
        redis,
        validator,
        store,
        intel,
        AnalyticsService(store, intel, redis, clock),
    )
