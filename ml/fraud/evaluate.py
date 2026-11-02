"""Fraud model metrics (SPEC 13.6)."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

MISSED_FRAUD_COST = 50.0  # a missed fraud costs 50 false alerts (cost matrix)
FALSE_ALERT_COST = 1.0


def threshold_at_fpr(scores: np.ndarray, y: np.ndarray, fpr: float) -> float:
    """Smallest threshold whose false-positive rate on negatives is ≤ fpr."""
    neg = np.sort(scores[y == 0])
    if len(neg) == 0:
        return 0.5
    k = int(np.floor(len(neg) * (1 - fpr)))
    k = min(max(k, 0), len(neg) - 1)
    return float(np.nextafter(neg[k], np.inf))


def recall_at(scores: np.ndarray, y: np.ndarray, threshold: float) -> float:
    pos = y == 1
    return float((scores[pos] >= threshold).mean()) if pos.any() else 0.0


def fpr_at(scores: np.ndarray, y: np.ndarray, threshold: float) -> float:
    neg = y == 0
    return float((scores[neg] >= threshold).mean()) if neg.any() else 0.0


def cost_optimal_threshold(scores: np.ndarray, y: np.ndarray) -> float:
    """Minimise 50·FN + 1·FP over candidate thresholds (validation set)."""
    candidates = np.unique(np.quantile(scores, np.linspace(0.5, 0.9999, 400)))
    best_t, best_cost = 0.5, float("inf")
    for t in candidates:
        alert = scores >= t
        cost = MISSED_FRAUD_COST * float(((~alert) & (y == 1)).sum()) + FALSE_ALERT_COST * float(
            (alert & (y == 0)).sum()
        )
        if cost < best_cost:
            best_t, best_cost = float(t), cost
    return best_t


def summarise(
    scores: np.ndarray, y: np.ndarray, amounts: np.ndarray, operating: float
) -> dict[str, float]:
    t1, t2 = threshold_at_fpr(scores, y, 0.01), threshold_at_fpr(scores, y, 0.02)
    caught = (scores >= t2) & (y == 1)
    alert = scores >= operating
    tp = float((alert & (y == 1)).sum())
    return {
        "pr_auc": float(average_precision_score(y, scores)) if y.any() else 0.0,
        "roc_auc": float(roc_auc_score(y, scores)) if 0 < y.sum() < len(y) else 0.0,
        "recall_at_fpr_1pct": recall_at(scores, y, t1),
        "recall_at_fpr_2pct": recall_at(scores, y, t2),
        "fpr_at_2pct_threshold": fpr_at(scores, y, t2),
        "value_weighted_recall_at_fpr_2pct": float(
            amounts[caught].sum() / max(1, amounts[y == 1].sum())
        ),
        "precision_at_operating_threshold": tp / max(1.0, float(alert.sum())),
        "recall_at_operating_threshold": recall_at(scores, y, operating),
        "fpr_at_operating_threshold": fpr_at(scores, y, operating),
        "operating_threshold": operating,
        "positives": float(y.sum()),
        "rows": float(len(y)),
    }


def predict_latency_p99_ms(predict_one: Callable[[], Any], n: int = 500) -> float:
    lat = []
    for _ in range(n):
        t0 = time.perf_counter()
        predict_one()
        lat.append((time.perf_counter() - t0) * 1000)
    return float(np.percentile(lat, 99))


def fairness(
    scores: np.ndarray, y: np.ndarray, groups: np.ndarray, threshold: float
) -> dict[str, Any]:
    """FPR by persona at the operating threshold; flag if max/min > 1.5."""
    by: dict[str, float] = {}
    for g in sorted(set(groups.tolist())):
        mask = (groups == g) & (y == 0)
        if mask.sum() >= 30:
            by[str(g)] = float((scores[mask] >= threshold).mean())
    values = list(by.values())
    floor = 1e-3  # avoid dividing by ~0 when a group has no false positives
    ratio = (max(values) / max(min(values), floor)) if values else 1.0
    return {"fpr_by_persona": by, "max_min_ratio": ratio, "flagged": ratio > 1.5}
