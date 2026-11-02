"""Scoring use case (SPEC 13.2): features → rules → model → combine → reasons → persist."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from pbip_common.clock import Clock
from pbip_common.errors import NotFound
from pbip_common.ids import uuid7
from pbip_features import FeatureStore, TransferContext, compute_features
from prometheus_client import Counter, Histogram

from risk_engine.domain.ports import AssessmentRepository, ModelScorer, NoModels, RulesSource
from risk_engine.domain.scoring import band_for, combine, reasons, run_rules

SCORE_LATENCY = Histogram(
    "risk_score_latency_seconds",
    "Scoring latency",
    buckets=(0.005, 0.01, 0.02, 0.04, 0.06, 0.08, 0.1, 0.15, 0.25, 0.5),
)
BANDS = Counter("risk_band_total", "Decisions by band", ["band", "subject_type"])
SHADOW = Counter("shadow_scores_total", "Challenger (shadow) scores computed")


@dataclass(frozen=True)
class ScoreRequest:
    subject_type: str
    subject_id: str
    customer_id: str
    amount_minor: int
    transfer_type: str
    source_account_id: str | None = None
    payee_id: str | None = None
    device_id: str | None = None
    city: str | None = None
    questionnaire_flag: bool = False
    occurred_at: datetime | None = None


class ScoringService:
    def __init__(
        self,
        store: FeatureStore,
        rules: RulesSource,
        assessments: AssessmentRepository,
        clock: Clock,
        models: ModelScorer | None = None,
    ) -> None:
        self.store = store
        self.rules = rules
        self._assessments = assessments
        self._clock = clock
        self.models: ModelScorer = models or NoModels()

    async def features_for(self, req: ScoreRequest, at: float) -> dict[str, Any]:
        state = await self.store.load(req.customer_id, req.source_account_id, req.payee_id, at)
        return compute_features(
            state,
            TransferContext(
                at=at,
                amount_minor=req.amount_minor,
                transfer_type=req.transfer_type,
                payee_id=req.payee_id,
                device_id=req.device_id,
                city=req.city,
                questionnaire_flag=req.questionnaire_flag,
            ),
        )

    async def score(self, req: ScoreRequest) -> dict[str, Any]:
        started = time.perf_counter()
        now = self._clock.now()
        features = await self.features_for(req, (req.occurred_at or now).timestamp())
        version, rules = await self.rules.active()
        result = run_rules(rules, features)
        champion = self.models.champion(features)
        ml_score, model_version, contributions = champion if champion else (None, None, [])
        score = combine(result.rule_score, result.floor_band, ml_score)
        band = band_for(score)
        why = reasons(result, features, contributions)
        shadow = self.models.challenger(features)  # stored only; never affects the decision
        if shadow:
            SHADOW.inc()
        latency_ms = round((time.perf_counter() - started) * 1000)
        assessment_id = uuid7()
        row = {
            "id": assessment_id,
            "subject_type": req.subject_type,
            "subject_id": req.subject_id,
            "customer_id": req.customer_id,
            "score": score,
            "band": band,
            "rule_score": result.rule_score,
            "ml_score": ml_score,
            "floor_band": result.floor_band,
            "reasons": why,
            "features": features,
            "fired_rules": [
                {
                    "rule_key": r.rule_key,
                    "version": r.version,
                    "weight": r.score_weight,
                    "floor_band": r.floor_band,
                }
                for r in result.fired
            ],
            "model_version": model_version,
            "ruleset_version": version,
            "shadow_model_version": shadow[1] if shadow else None,
            "shadow_score": shadow[0] if shadow else None,
            "latency_ms": latency_ms,
            "decision_source": "ENGINE",
            "created_at": now,
        }
        await self._assessments.save(
            row,
            {
                "assessment_id": str(assessment_id),
                "subject_type": req.subject_type,
                "subject_id": req.subject_id,
                "customer_id": req.customer_id,
                "score": score,
                "band": band,
                "reasons": why,
                "model_version": model_version,
                "ruleset_version": version,
                "created_at": now.isoformat(),
            },
        )
        BANDS.labels(band, req.subject_type).inc()
        SCORE_LATENCY.observe(time.perf_counter() - started)
        return {
            "assessment_id": str(assessment_id),
            "score": score,
            "band": band,
            "reasons": why,
            "model_version": model_version,
            "ruleset_version": version,
        }

    async def get(self, assessment_id: UUID) -> dict[str, Any]:
        r = await self._assessments.get(assessment_id)
        if r is None:
            raise NotFound("assessment not found")
        r["id"] = str(r["id"])
        r["created_at"] = r["created_at"].isoformat()
        return r

    async def explain(self, assessment_id: UUID) -> dict[str, Any]:
        a = await self.get(assessment_id)
        lines = [f"Risk score {a['score']} out of 1000, so the decision band is {a['band']}."]
        if a["floor_band"]:
            lines.append(f"A hard rule requires at least {a['floor_band']}.")
        if a["ml_score"] is not None:
            lines.append(
                f"Rules contributed {a['rule_score']}; model {a['model_version']} "
                f"contributed {a['ml_score']}."
            )
        else:
            lines.append(f"Rules contributed {a['rule_score']} (ruleset v{a['ruleset_version']}).")
        lines += [f"- {r['text']}" for r in a["reasons"]]
        return {
            "assessment_id": a["id"],
            "summary": "\n".join(lines),
            "reasons": a["reasons"],
            "fired_rules": a["fired_rules"],
            "shap": [r for r in a["reasons"] if str(r["code"]).startswith("ML_")],
            "features": a["features"],
            "decision_source": a["decision_source"],
            "model_version": a["model_version"],
            "ruleset_version": a["ruleset_version"],
        }
