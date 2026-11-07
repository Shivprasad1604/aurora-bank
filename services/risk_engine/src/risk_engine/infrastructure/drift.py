"""Nightly drift job (SPEC 13.4): PSI of the top-10 features and of the score vs. the champion's
training baseline, plus alert rate by band. PSI > 0.2 raises the dashboard alert."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

import numpy as np
from pbip_common.clock import Clock
from pbip_common.ids import uuid7
from prometheus_client import Gauge

from risk_engine.infrastructure.governance_repository import SqlGovernanceStore
from risk_engine.infrastructure.models import FraudModel, columns, encode

FEATURE_PSI = Gauge(
    "feature_psi",
    "Population stability index vs training",
    ["feature"],
    multiprocess_mode="livemax",
)
SCORE_PSI = Gauge("score_psi", "PSI of the ML score vs training", multiprocess_mode="livemax")
PSI_ALERT = 0.2
EPS = 1e-4


def psi(expected: list[float], actual: list[float]) -> float:
    total = 0.0
    for e, a in zip(expected, actual, strict=True):
        e, a = max(e, EPS), max(a, EPS)
        total += (a - e) * math.log(a / e)
    return round(total, 4)


def proportions(values: np.ndarray, edges: list[float]) -> list[float]:
    counts, _ = np.histogram(values, bins=np.r_[-np.inf, np.array(edges), np.inf])
    result: list[float] = (counts / max(1, counts.sum())).tolist()
    return result


async def run_drift(
    store: SqlGovernanceStore,
    model: FraudModel | None,
    clock: Clock,
    window: timedelta = timedelta(days=1),
) -> dict[str, Any]:
    now = clock.now()
    async with store.unit() as tx:
        rows = await tx.recent_features(now - window)
    bands = dict.fromkeys(("ALLOW", "STEP_UP", "HOLD", "BLOCK"), 0)
    for r in rows:
        bands[r["band"]] += 1
    feature_psi: dict[str, float] = {}
    score_psi = None
    if model is not None and rows and model.baseline:
        x = np.array([encode(r["features"]) for r in rows], dtype=np.float64)
        cols = columns()
        for name, ref in model.baseline.get("features", {}).items():
            i = cols.index(name)
            feature_psi[name] = psi(ref["props"], proportions(x[:, i], ref["edges"]))
            FEATURE_PSI.labels(name).set(feature_psi[name])
        scores = np.array([r["ml_score"] for r in rows if r["ml_score"] is not None], dtype=float)
        if len(scores):
            ref = model.baseline["score"]
            score_psi = psi(ref["props"], proportions(scores, ref["edges"]))
            SCORE_PSI.set(score_psi)
    report = {
        "id": uuid7(),
        "run_at": now,
        "model_version": model.version if model else None,
        "feature_psi": feature_psi,
        "score_psi": score_psi,
        "alert_rate_by_band": {k: v / max(1, len(rows)) for k, v in bands.items()},
    }
    async with store.unit() as tx:
        await tx.insert_drift(report)
    alerts = [k for k, v in feature_psi.items() if v > PSI_ALERT]
    if score_psi is not None and score_psi > PSI_ALERT:
        alerts.append("score")
    return {
        **report,
        "id": str(report["id"]),
        "run_at": now.isoformat(),
        "rows": len(rows),
        "drift_alerts": alerts,
    }
