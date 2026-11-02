"""Ports implemented by infrastructure (persistence, ruleset source, models)."""

from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from risk_engine.domain.rules import Rule


class RulesSource(Protocol):
    async def active(self) -> tuple[int, list[Rule]]: ...

    def invalidate(self) -> None: ...


class AssessmentRepository(Protocol):
    async def save(self, row: dict[str, Any], event: dict[str, Any]) -> None:
        """Insert the assessment and its RiskAssessed outbox event in one transaction."""
        ...

    async def get(self, assessment_id: UUID) -> dict[str, Any] | None: ...


class ModelScorer(Protocol):
    """Champion/challenger scoring (Phase 4). Returns (score 0–1000, version, contributions)."""

    def champion(
        self, features: dict[str, Any]
    ) -> tuple[int, str, list[dict[str, Any]]] | None: ...

    def challenger(self, features: dict[str, Any]) -> tuple[int, str] | None: ...


class NoModels:
    def champion(self, features: dict[str, Any]) -> tuple[int, str, list[dict[str, Any]]] | None:
        return None

    def challenger(self, features: dict[str, Any]) -> tuple[int, str] | None:
        return None
