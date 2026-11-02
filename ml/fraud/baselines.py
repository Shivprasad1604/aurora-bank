"""Baselines the model must beat: rules-only, logistic regression, Isolation Forest."""

from __future__ import annotations

from typing import Any

import numpy as np
from risk_engine.domain.rules import DEFAULT_RULES, Rule
from risk_engine.domain.scoring import combine, run_rules
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

RULES = [Rule(id=r["rule_key"], **r) for r in DEFAULT_RULES]


def rules_only(rows: list[dict[str, Any]]) -> np.ndarray:
    out = []
    for f in rows:
        r = run_rules(RULES, f)
        out.append(combine(r.rule_score, r.floor_band, None) / 1000)
    return np.array(out)


def logistic(x_train: np.ndarray, y_train: np.ndarray, x_test: np.ndarray) -> np.ndarray:
    model = make_pipeline(
        StandardScaler(),
        LogisticRegression(class_weight="balanced", max_iter=2000, random_state=42),
    )
    model.fit(x_train, y_train)
    return np.asarray(model.predict_proba(x_test)[:, 1])


def isolation_forest(x_train: np.ndarray, x_test: np.ndarray) -> np.ndarray:
    model = IsolationForest(n_estimators=200, random_state=42, contamination="auto")
    model.fit(x_train)
    return np.asarray(-model.score_samples(x_test))  # higher = more anomalous
