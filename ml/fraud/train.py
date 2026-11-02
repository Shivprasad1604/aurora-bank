"""`make train-fraud`: train, evaluate, gate and register the fraud model (SPEC 13.6).

    uv run python -m fraud.train --data data/out [--mlflow-uri http://localhost:5000] [--relaxed]

Exit code 1 (and no registration) if the UC09-AC5 gates are not met.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
import polars as pl
from pbip_features import InMemoryStore
from risk_engine.infrastructure.models import FraudModel, columns, encode
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score

from fraud import baselines
from fraud.evaluate import (
    cost_optimal_threshold,
    fairness,
    predict_latency_p99_ms,
    summarise,
)
from fraud.features import feature_rows

GATE_RECALL_AT_FPR2 = 0.80
RELAXED_RECALL_AT_FPR2 = 0.40  # CI smoke on the small dataset
ARTIFACTS = Path(__file__).resolve().parent / "artifacts"


@dataclass
class Split:
    train: np.ndarray
    valid: np.ndarray
    test: np.ndarray


def time_split(ts: np.ndarray) -> Split:
    """Months 1–4 train, month 5 validation, month 6 test (by calendar month of the data);
    with fewer than 3 months, 60/20/20 by time."""
    months = np.array([np.datetime64(int(t), "s").astype("datetime64[M]") for t in ts])
    uniq = sorted(set(months.tolist()))
    if len(uniq) >= 3:
        return Split(months < uniq[-2], months == uniq[-2], months == uniq[-1])
    q60, q80 = np.quantile(ts, [0.6, 0.8])
    return Split(ts < q60, (ts >= q60) & (ts < q80), ts >= q80)


def data_hash(data: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(data.glob("*.parquet")):
        h.update(f.name.encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def git_commit() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def baseline_histograms(
    x: np.ndarray, scores: np.ndarray, importance: np.ndarray, cols: list[str]
) -> dict[str, Any]:
    """Decile bins for the top-10 features and the score (PSI drift reference)."""
    top = [int(i) for i in np.argsort(-importance)[:10]]
    feats = {}
    for i in top:
        edges = np.unique(np.quantile(x[:, i], np.linspace(0, 1, 11)))
        counts, _ = np.histogram(x[:, i], bins=np.r_[-np.inf, edges[1:-1], np.inf])
        feats[cols[i]] = {"edges": edges[1:-1].tolist(), "props": (counts / counts.sum()).tolist()}
    s_counts, _ = np.histogram(scores, bins=np.linspace(0, 1000, 11))
    return {
        "features": feats,
        "score": {
            "edges": np.linspace(0, 1000, 11)[1:-1].tolist(),
            "props": (s_counts / max(1, s_counts.sum())).tolist(),
        },
    }


def train(
    data: Path,
    *,
    relaxed: bool = False,
    mlflow_uri: str | None = None,
    hmac_key: bytes = b"dev-only-hmac-key-change-me-0123456789",
    out_dir: Path = ARTIFACTS,
    card: Path | None = None,
    label_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    rows = asyncio.run(feature_rows(InMemoryStore(), data, hmac_key))
    # UC10-AC5: analyst/customer case outcomes override synthetic labels on retraining.
    for r in rows:
        override = (label_overrides or {}).get(r["transfer_id"])
        if override is not None:
            r["label"], r["fraud_label"] = int(override != "GENUINE"), override
    customers = {
        c["customer_id"]: c["persona"]
        for c in pl.read_parquet(data / "customers.parquet").iter_rows(named=True)
    }
    x = np.array([encode(r) for r in rows], dtype=np.float64)
    y = np.array([r["label"] for r in rows], dtype=np.int32)
    ts = np.array([r["occurred_at"] for r in rows])
    amounts = np.array([r["amount_minor"] for r in rows], dtype=np.float64)
    personas = np.array([customers.get(r["customer_id"], "unknown") for r in rows])
    sp = time_split(ts)
    cols = columns()
    pos, neg = int(y[sp.train].sum()), int((1 - y[sp.train]).sum())
    params = {
        "objective": "binary",
        "learning_rate": 0.05,
        "num_leaves": 31,
        "min_child_samples": 20,
        "feature_fraction": 0.9,
        "bagging_fraction": 0.9,
        "bagging_freq": 1,
        "scale_pos_weight": neg / max(1, pos),
        "seed": 42,
        "deterministic": True,
        "verbose": -1,
        "metric": "average_precision",
    }
    booster = lgb.train(
        params,
        lgb.Dataset(x[sp.train], y[sp.train], feature_name=_safe(cols)),
        num_boost_round=1000,
        valid_sets=[lgb.Dataset(x[sp.valid], y[sp.valid], feature_name=_safe(cols))],
        callbacks=[lgb.early_stopping(50, verbose=False)],
    )
    raw_valid = booster.predict(x[sp.valid], num_iteration=booster.best_iteration)
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(raw_valid, y[sp.valid])
    model = FraudModel("pending", booster, iso.X_thresholds_.tolist(), iso.y_thresholds_.tolist())
    p_valid = model.proba(x[sp.valid])
    model.threshold = cost_optimal_threshold(p_valid, y[sp.valid])
    p_test = model.proba(x[sp.test])
    metrics = summarise(p_test, y[sp.test], amounts[sp.test], model.threshold)
    metrics["valid_pr_auc"] = float(average_precision_score(y[sp.valid], p_valid))
    metrics["best_iteration"] = float(booster.best_iteration)
    one = x[sp.test][:1]
    metrics["predict_latency_p99_ms"] = predict_latency_p99_ms(lambda: model.proba(one))
    test_rows = [r for r, keep in zip(rows, sp.test, strict=True) if keep]
    base = {
        "rules_only": summarise(baselines.rules_only(test_rows), y[sp.test], amounts[sp.test], 0.6),
        "logistic_regression": summarise(
            baselines.logistic(x[sp.train], y[sp.train], x[sp.test]),
            y[sp.test],
            amounts[sp.test],
            0.5,
        ),
        "isolation_forest": summarise(
            baselines.isolation_forest(x[sp.train], x[sp.test]),
            y[sp.test],
            amounts[sp.test],
            float("inf"),
        ),
    }
    fair = fairness(p_test, y[sp.test], personas[sp.test], model.threshold)
    gate = RELAXED_RECALL_AT_FPR2 if relaxed else GATE_RECALL_AT_FPR2
    passed = metrics["recall_at_fpr_2pct"] >= gate
    importance = booster.feature_importance("gain")
    model.baseline = baseline_histograms(
        x[sp.train], model.proba(x[sp.train]) * 1000, importance, cols
    )
    report: dict[str, Any] = {
        "metrics": metrics,
        "baselines": base,
        "fairness": fair,
        "gate": gate,
        "passed": passed,
        "data_hash": data_hash(data),
        "git_commit": git_commit(),
        "params": params,
        "split": {
            "train": int(sp.train.sum()),
            "valid": int(sp.valid.sum()),
            "test": int(sp.test.sum()),
            "fraud_train": pos,
            "fraud_valid": int(y[sp.valid].sum()),
            "fraud_test": int(y[sp.test].sum()),
        },
        "top_features": [cols[i] for i in np.argsort(-importance)[:10]],
    }
    version = None
    if passed:
        version = _register(model, report, mlflow_uri, out_dir)
    report["version"] = version
    if card is not None:
        card.write_text(model_card(report), encoding="utf-8")
    return report


def _safe(cols: list[str]) -> list[str]:
    return [c.replace("=", "__") for c in cols]


def _register(
    model: FraudModel, report: dict[str, Any], mlflow_uri: str | None, out_dir: Path
) -> str:
    if not mlflow_uri:
        model.version = f"local-{report['data_hash'][:8]}"
        model.metrics = report["metrics"]
        model.save(out_dir / model.version)
        return model.version
    import mlflow
    from mlflow.tracking import MlflowClient

    mlflow.set_tracking_uri(mlflow_uri)
    mlflow.set_experiment("fraud")
    client = MlflowClient()
    with contextlib.suppress(Exception):  # already registered
        client.create_registered_model("fraud-lgbm")
    n = len(client.search_model_versions("name='fraud-lgbm'")) + 1
    model.version = f"fraud-lgbm-v{n}"
    model.metrics = report["metrics"]
    local = out_dir / model.version
    model.save(local)
    with mlflow.start_run(run_name=model.version) as run:
        mlflow.log_params({k: v for k, v in report["params"].items() if k != "metric"})
        mlflow.log_metrics({k: float(v) for k, v in report["metrics"].items()})
        mlflow.log_metrics(
            {f"baseline_{b}_pr_auc": m["pr_auc"] for b, m in report["baselines"].items()}
        )
        mlflow.set_tags(
            {
                "data_hash": report["data_hash"],
                "git_commit": report["git_commit"],
                "fairness_flagged": str(report["fairness"]["flagged"]),
            }
        )
        mlflow.log_artifacts(str(local), artifact_path="model")
        mlflow.log_text(json.dumps(report, indent=1, default=str), "report.json")
        client.create_model_version(
            "fraud-lgbm", f"{run.info.artifact_uri}/model", run_id=run.info.run_id
        )
    return model.version


def model_card(r: dict[str, Any]) -> str:
    m, b, f, s = r["metrics"], r["baselines"], r["fairness"], r["split"]
    lines = [
        "# Model card — fraud-lgbm",
        "",
        f"- **Version:** {r['version'] or 'not registered (gates failed)'}",
        f"- **Data hash:** `{r['data_hash']}` · **Git commit:** `{r['git_commit']}`",
        "- **Model:** LightGBM binary classifier with `scale_pos_weight`, early stopping on "
        "validation PR-AUC, isotonic calibration on the validation month.",
        "- **Intended use:** real-time scoring of outgoing payee transfers at Aurora Bank "
        "(simulated). Blended with rules: `max(floor, round(0.4·rule + 0.6·ml))`.",
        "- **Training data:** synthetic only (SPEC 19). Time-based split: months 1–4 train, "
        "month 5 validation, month 6 test.",
        f"- **Rows:** train {s['train']} ({s['fraud_train']} fraud) · validation {s['valid']} "
        f"({s['fraud_valid']}) · test {s['test']} ({s['fraud_test']})",
        "",
        "## Test-set metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
        *[f"| {k} | {v:.4f} |" for k, v in m.items()],
        "",
        f"**Gate (UC09-AC5):** recall at FPR ≤ 2% ≥ {r['gate']:.2f} → "
        f"**{'PASSED' if r['passed'] else 'FAILED'}**",
        "",
        "## Baselines (test set)",
        "",
        "| Model | PR-AUC | Recall @ FPR 2% |",
        "|---|---|---|",
        f"| **fraud-lgbm** | {m['pr_auc']:.3f} | {m['recall_at_fpr_2pct']:.3f} |",
        *[f"| {k} | {v['pr_auc']:.3f} | {v['recall_at_fpr_2pct']:.3f} |" for k, v in b.items()],
        "",
        "## Operating threshold",
        "",
        f"Chosen on validation by minimising `50 × missed fraud + 1 × false alert`: "
        f"p ≥ {m['operating_threshold']:.3f} (ml_score ≥ {round(1000 * m['operating_threshold'])})."
        " Band boundaries (300/600/850) apply to the blended score.",
        "",
        "## Fairness (FPR by persona at the operating threshold)",
        "",
        "| Persona | FPR |",
        "|---|---|",
        *[f"| {k} | {v:.4f} |" for k, v in f["fpr_by_persona"].items()],
        "",
        f"Max/min ratio {f['max_min_ratio']:.2f} → "
        f"{'**FLAGGED** (> 1.5): review before promotion' if f['flagged'] else 'within 1.5'}.",
        "",
        "## Top features (gain)",
        "",
        *[f"- `{c}`" for c in r["top_features"]],
        "",
        "## Limitations",
        "",
        "- Trained on synthetic scenarios; real fraud patterns differ and drift.",
        "- 'Subtle' fraud (new device only, normal amount) is the hardest class.",
        "- Reason codes use LightGBM TreeSHAP contributions mapped to plain language.",
    ]
    return "\n".join(lines) + "\n"


def db_labels(dsn: str) -> dict[str, str]:
    """Analyst and customer outcomes recorded by fraud operations (risk.fraud_labels)."""
    import asyncpg

    async def fetch() -> dict[str, str]:
        conn = await asyncpg.connect(dsn)
        try:
            rows = await conn.fetch(
                "SELECT entity_id, label FROM risk.fraud_labels "
                "WHERE source IN ('ANALYST', 'CUSTOMER')"
            )
        finally:
            await conn.close()
        return {r["entity_id"]: r["label"] for r in rows}

    return asyncio.run(fetch())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="train-fraud")
    ap.add_argument("--data", type=Path, default=Path("data/out"))
    ap.add_argument("--mlflow-uri", default=None)
    ap.add_argument("--relaxed", action="store_true", help="CI smoke gates (small dataset)")
    ap.add_argument("--db-labels", default=None, help="DSN: merge analyst labels from risk DB")
    ap.add_argument("--card", type=Path, default=Path(__file__).resolve().parent / "model_card.md")
    args = ap.parse_args(argv)
    overrides = db_labels(args.db_labels) if args.db_labels else None
    report = train(
        args.data,
        relaxed=args.relaxed,
        mlflow_uri=args.mlflow_uri,
        card=args.card,
        label_overrides=overrides,
    )
    report["analyst_labels"] = len(overrides or {})
    m = report["metrics"]
    sys.stdout.write(
        json.dumps(
            {
                "version": report["version"],
                "passed": report["passed"],
                "recall_at_fpr_2pct": round(m["recall_at_fpr_2pct"], 4),
                "pr_auc": round(m["pr_auc"], 4),
                "fairness_flagged": report["fairness"]["flagged"],
            }
        )
        + "\n"
    )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
