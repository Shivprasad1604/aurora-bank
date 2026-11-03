"""Fraud model artefact: encoding, LightGBM booster, isotonic calibration, TreeSHAP reasons.

The same class is used by training (`ml/fraud/train.py`) to save and by the engine to load,
so encoding can never drift between the two. Calibration is stored as the isotonic step
function's knots and applied with `numpy.interp` (no scikit-learn on the scoring path).
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import structlog

log = structlog.get_logger(__name__)

NUMERIC = [
    "txn_count_10m",
    "txn_count_1h",
    "txn_count_24h",
    "amount_to_p95_90d_ratio",
    "amount_to_balance_ratio",
    "balance_drain_ratio_60m",
    "payee_age_hours",
    "payee_reputation_reports",
    "geo_distance_km_from_usual",
    "failed_logins_30m",
    "hours_since_password_change",
    "hour_of_day_deviation",
    "customer_tenure_days",
]
BOOLS = [
    "is_first_transfer_to_payee",
    "new_device_24h",
    "new_city_24h",
    "is_night",
    "questionnaire_flag",
]
CATEGORIES = {
    "payee_name_check_result": ["MATCH", "CLOSE_MATCH", "NO_MATCH", "NONE"],
    "transfer_type": ["OWN", "INTERNAL", "EXTERNAL"],
}
LOG_AMOUNT = "log_amount"


def columns() -> list[str]:
    cols = [LOG_AMOUNT, *NUMERIC, *BOOLS]
    for name, values in CATEGORIES.items():
        cols += [f"{name}={v}" for v in values]
    return cols


def source_feature(column: str) -> str:
    if column == LOG_AMOUNT:
        return "amount_minor"
    return column.split("=", 1)[0]


def encode(f: dict[str, Any]) -> list[float]:
    row = [math.log1p(float(f.get("amount_minor", 0)) / 100)]
    row += [float(f.get(n, 0) or 0) for n in NUMERIC]
    row += [1.0 if f.get(n) else 0.0 for n in BOOLS]
    for name, values in CATEGORIES.items():
        row += [1.0 if f.get(name) == v else 0.0 for v in values]
    return row


ML_TEXT = {
    "amount_minor": "The amount is unusual for you",
    "amount_to_p95_90d_ratio": "Amount is {v:.1f}× larger than your usual payments",
    "amount_to_balance_ratio": "This payment is a large share of your balance",
    "balance_drain_ratio_60m": "Most of your balance is leaving in a short time",
    "txn_count_10m": "{v:.0f} payments in the last 10 minutes",
    "txn_count_1h": "Many payments in the last hour",
    "txn_count_24h": "Many payments today",
    "payee_age_hours": "This payee was added recently",
    "payee_reputation_reports": "The receiving account has been reported",
    "geo_distance_km_from_usual": "You're about {v:.0f} km from where you usually bank",
    "failed_logins_30m": "Recent failed sign-in attempts",
    "hours_since_password_change": "Your password was changed recently",
    "hour_of_day_deviation": "An unusual time of day for you",
    "customer_tenure_days": "A relatively new relationship with us",
    "is_first_transfer_to_payee": "First payment to this payee",
    "new_device_24h": "A device we haven't seen before",
    "new_city_24h": "A new location",
    "is_night": "A payment at night",
    "questionnaire_flag": "Safety questions suggested a scam",
    "payee_name_check_result": "The payee's name check result",
    "transfer_type": "The type of transfer",
}


@dataclass
class FraudModel:
    version: str
    booster: lgb.Booster
    calib_x: list[float]
    calib_y: list[float]
    threshold: float = 0.5
    metrics: dict[str, Any] = field(default_factory=dict)
    baseline: dict[str, Any] = field(default_factory=dict)  # histograms for drift (PSI)

    def proba(self, X: np.ndarray) -> np.ndarray:  # noqa: N803
        # Single-threaded: OpenMP fan-out per row only adds contention under concurrent load.
        raw = self.booster.predict(X, num_threads=1)
        return np.clip(np.interp(raw, self.calib_x, self.calib_y), 0.0, 1.0)

    def score(self, features: dict[str, Any]) -> tuple[int, list[dict[str, Any]]]:
        x = np.array([encode(features)], dtype=np.float64)
        p = float(self.proba(x)[0])
        # The last contribution column is the expected value, not a feature.
        contrib = self.booster.predict(x, pred_contrib=True, num_threads=1)[0][:-1]
        by_feature: dict[str, float] = {}
        for col, c in zip(columns(), contrib, strict=True):
            by_feature[source_feature(col)] = by_feature.get(source_feature(col), 0.0) + float(c)
        top = sorted(((k, v) for k, v in by_feature.items() if v > 0), key=lambda kv: -kv[1])[:3]
        reasons = []
        for name, value in top:
            template = ML_TEXT.get(name, name)
            try:
                text = template.format(v=float(features.get(name, 0) or 0))
            except (ValueError, TypeError):
                text = template
            reasons.append(
                {"code": f"ML_{name.upper()}", "text": text, "contribution": round(value, 4)}
            )
        return round(p * 1000), reasons

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.booster.save_model(str(directory / "model.txt"))
        (directory / "meta.json").write_text(
            json.dumps(
                {
                    "version": self.version,
                    "columns": columns(),
                    "calib_x": self.calib_x,
                    "calib_y": self.calib_y,
                    "threshold": self.threshold,
                    "metrics": self.metrics,
                    "baseline": self.baseline,
                },
                indent=1,
            ),
            encoding="utf-8",
        )

    @classmethod
    def load(cls, directory: Path) -> FraudModel:
        meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        if meta["columns"] != columns():
            raise ValueError("model was trained with a different feature encoding")
        booster = lgb.Booster(model_file=str(directory / "model.txt"))
        return cls(
            meta["version"],
            booster,
            meta["calib_x"],
            meta["calib_y"],
            meta["threshold"],
            meta.get("metrics", {}),
            meta.get("baseline", {}),
        )


class LoadedModels:
    """ModelScorer port implementation: champion decides (blended), challenger is shadow-only."""

    def __init__(
        self, champion: FraudModel | None = None, challenger: FraudModel | None = None
    ) -> None:
        self.champion_model = champion
        self.challenger_model = challenger
        self.shadow_latency_ms: list[float] = []

    def set(self, champion: Any | None, challenger: Any | None) -> None:
        # Atomic swap: in-flight requests finish with the objects they already read.
        self.champion_model, self.challenger_model = champion, challenger

    def versions(self) -> tuple[str | None, str | None]:
        return (
            self.champion_model.version if self.champion_model else None,
            self.challenger_model.version if self.challenger_model else None,
        )

    def champion(self, features: dict[str, Any]) -> tuple[int, str, list[dict[str, Any]]] | None:
        if self.champion_model is None:
            return None
        score, reasons = self.champion_model.score(features)
        return score, self.champion_model.version, reasons

    def challenger(self, features: dict[str, Any]) -> tuple[int, str] | None:
        if self.challenger_model is None:
            return None
        t0 = time.perf_counter()
        try:
            score, _ = self.challenger_model.score(features)
        except Exception:  # a broken challenger must never affect the decision path
            log.exception("challenger_scoring_failed")
            return None
        self.shadow_latency_ms = [*self.shadow_latency_ms[-999:], (time.perf_counter() - t0) * 1000]
        return score, self.challenger_model.version
