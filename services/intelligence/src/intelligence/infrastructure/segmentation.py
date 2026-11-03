"""Customer segmentation (SPEC 14, UC11-AC3): standardise → KMeans with k from 4–6 chosen by
silhouette, fixed seed → readable names from centroid rules.

Shared by the nightly job (intelligence workers) and `ml/segmentation/train.py` (report).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from intelligence.domain.segments import describe, unique_names

FEATURES = [
    "recency",
    "frequency",
    "monetary",
    "savings_rate",
    "engagement",
    "lifestyle_share",
    "essentials_share",
    "health_share",
    "investments_share",
]
LIFESTYLE = ("Dining", "Travel", "Shopping", "Entertainment")
ESSENTIALS = ("Groceries", "Utilities", "Rent", "EMI", "Education")
SEED = 42
MODEL_VERSION = "kmeans-v1"


def features(profile: dict[str, Any]) -> list[float]:
    shares: dict[str, float] = profile.get("spend_by_category") or {}
    extras: dict[str, Any] = profile.get("extras") or {}
    income = max(int(profile["monthly_income_minor"]), 1)
    return [
        -float(extras.get("recency_days", 30)),
        float(np.log1p(extras.get("txn_per_month", 0))),
        float(np.log1p(profile["monthly_spend_minor"] / 100)),
        float(np.clip(profile["savings_rate"], -1.0, 1.0)),
        float(profile["engagement_score"]),
        sum(shares.get(c, 0.0) for c in LIFESTYLE),
        sum(shares.get(c, 0.0) for c in ESSENTIALS),
        float(shares.get("Health", 0.0)),
        min(float(extras.get("investments_minor", 0)) / income, 1.0),
    ]


@dataclass(frozen=True)
class SegmentationResult:
    k: int
    silhouette: float
    by_k: dict[int, float]
    labels: list[str]  # segment code per input row
    segments: list[dict[str, Any]]


def fit(rows: list[list[float]], seed: int = SEED, ks: range = range(4, 7)) -> SegmentationResult:
    x = np.asarray(rows, dtype=float)
    z = StandardScaler().fit_transform(x)
    z = np.nan_to_num(z)
    scores: dict[int, float] = {}
    models: dict[int, KMeans] = {}
    for k in ks:
        km = KMeans(n_clusters=k, n_init=10, random_state=seed).fit(z)
        models[k] = km
        scores[k] = float(silhouette_score(z, km.labels_, random_state=seed))
    best = max(scores, key=lambda k: (scores[k], -k))
    km = models[best]
    centroids = [
        dict(zip(FEATURES, (float(v) for v in c), strict=True)) for c in km.cluster_centers_
    ]
    names = unique_names(centroids)
    sizes = np.bincount(km.labels_, minlength=best)
    segments = []
    for i, code in enumerate(names):
        name, desc = describe(code)
        segments.append(
            {
                "code": code,
                "name": name,
                "description": desc,
                "centroid": {k: round(v, 4) for k, v in centroids[i].items()},
                "size": int(sizes[i]),
                "model_version": MODEL_VERSION,
            }
        )
    return SegmentationResult(
        best, round(scores[best], 4), scores, [names[int(lbl)] for lbl in km.labels_], segments
    )
