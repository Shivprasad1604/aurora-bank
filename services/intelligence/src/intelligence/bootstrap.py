"""Composition root for intelligence."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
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
from intelligence.assistant.core_client import CoreReader, HttpCoreClient
from intelligence.assistant.evals import AssistantEvals
from intelligence.assistant.kb import Embedder, KnowledgeBase, build_embedder, load_docs
from intelligence.assistant.orchestrator import Assistant
from intelligence.assistant.providers import LLMProvider, build_provider
from intelligence.assistant.store import AssistantStore
from intelligence.assistant.tools import Tools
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
    kb: KnowledgeBase
    assistant_store: AssistantStore
    assistant: Assistant
    evals: AssistantEvals

    async def reindex_kb(self) -> dict[str, int]:
        return await self.kb.reindex(load_docs(Path(self.settings.kb_dir)))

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
    provider: LLMProvider | None = None,
    embedder: Embedder | None = None,
    core: CoreReader | None = None,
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
    kb = KnowledgeBase(
        sm, embedder or build_embedder(settings.kb_embedder, settings.kb_cache_dir or None)
    )
    provider = provider or build_provider(
        settings.llm_provider,
        settings.llm_model,
        settings.llm_api_key.get_secret_value(),
        settings.llm_base_url,
        settings.llm_effort,
    )
    a_store = AssistantStore(sm)

    def tools_for(reader: CoreReader) -> Tools:
        return Tools(reader, intel, store, kb, clock)

    assistant = Assistant(
        provider,
        tools_for(core or HttpCoreClient(settings.payments_core_url)),
        a_store,
        intel,
        redis,
        clock,
    )
    evals = AssistantEvals(
        provider, intel, store, a_store, tools_for, redis, clock, Path(settings.evals_dir)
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
        kb,
        a_store,
        assistant,
        evals,
    )
