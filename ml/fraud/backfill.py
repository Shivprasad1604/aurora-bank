"""Backfill historical assessments + labels and bootstrap the first champion (dev/demo seed).

    uv run python -m fraud.backfill --data data/out --model-version fraud-lgbm-v1

Backtests replay "the last 30 days of stored feature snapshots" (SPEC 13.4); for a freshly
seeded environment those snapshots come from scoring the synthetic history here, with the
same feature code, rules and model the engine uses online.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg
import polars as pl
from pbip_features import InMemoryStore
from risk_engine.domain.rules import DEFAULT_RULES, Rule
from risk_engine.domain.scoring import band_for, combine, reasons, run_rules
from risk_engine.infrastructure.model_registry import ModelLoader

from fraud.features import feature_rows

RULES = [Rule(id=r["rule_key"], **r) for r in DEFAULT_RULES]


async def backfill(
    dsn: str, data: Path, version: str | None, mlflow_uri: str, model_dir: Path, hmac_key: bytes
) -> dict[str, Any]:
    if version == "latest":
        from mlflow.tracking import MlflowClient

        versions = MlflowClient(tracking_uri=mlflow_uri).search_model_versions("name='fraud-lgbm'")
        version = f"fraud-lgbm-v{max(int(v.version) for v in versions)}" if versions else None
    model = await ModelLoader(mlflow_uri, model_dir).load(version) if version else None
    rows = await feature_rows(InMemoryStore(), data, hmac_key)
    labels = pl.read_parquet(data / "fraud_labels.parquet")
    records = []
    for f in rows:
        features = {
            k: v
            for k, v in f.items()
            if k
            not in ("transfer_id", "customer_id", "occurred_at", "label", "fraud_label", "scenario")
        }
        r = run_rules(RULES, features)
        ml, contrib = model.score(features) if model else (None, [])
        score = combine(r.rule_score, r.floor_band, ml)
        records.append(
            (
                uuid.uuid4(),
                "TRANSFER",
                f["transfer_id"],
                f["customer_id"],
                score,
                band_for(score),
                r.rule_score,
                ml,
                r.floor_band,
                json.dumps(reasons(r, features, contrib)),
                json.dumps(features),
                json.dumps([{"rule_key": x.rule_key, "version": 1} for x in r.fired]),
                model.version if model else None,
                1,
                0,
                "ENGINE",
                datetime.fromtimestamp(f["occurred_at"], UTC),
            )
        )
    conn = await asyncpg.connect(dsn)
    try:
        async with conn.transaction():
            await conn.execute(
                "DELETE FROM risk.assessments WHERE latency_ms = 0 AND subject_type = 'TRANSFER'"
            )  # previous backfill only
            await conn.execute("TRUNCATE risk.fraud_labels")
            await conn.copy_records_to_table(
                "assessments",
                schema_name="risk",
                columns=[
                    "id",
                    "subject_type",
                    "subject_id",
                    "customer_id",
                    "score",
                    "band",
                    "rule_score",
                    "ml_score",
                    "floor_band",
                    "reasons",
                    "features",
                    "fired_rules",
                    "model_version",
                    "ruleset_version",
                    "latency_ms",
                    "decision_source",
                    "created_at",
                ],
                records=records,
            )
            await conn.copy_records_to_table(
                "fraud_labels",
                schema_name="risk",
                columns=["entity_id", "label", "source", "labelled_at"],
                records=[
                    (r["entity_id"], r["label"], r["source"], r["labelled_at"])
                    for r in labels.iter_rows(named=True)
                ],
            )
            if version:
                exists = await conn.fetchval(
                    "SELECT count(*) FROM risk.model_deployments "
                    "WHERE role = 'CHAMPION' AND status = 'ACTIVE'"
                )
                if not exists:
                    await conn.execute(
                        "INSERT INTO risk.model_deployments (id, model_name, model_version, role,"
                        " status, requested_by, approved_by, activated_at, metrics) VALUES ($1,"
                        " 'fraud-lgbm', $2, 'CHAMPION', 'ACTIVE', 'bootstrap', 'bootstrap', now(),"
                        " $3)",
                        uuid.uuid4(),
                        version,
                        json.dumps(model.metrics if model else {}),
                    )
    finally:
        await conn.close()
    return {"assessments": len(records), "labels": labels.height, "champion": version}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="risk-backfill")
    ap.add_argument("--data", type=Path, default=Path("data/out"))
    ap.add_argument("--dsn", default="postgresql://pbip_admin:change-me-admin@localhost:5432/pbip")
    ap.add_argument("--model-version", default=None)
    ap.add_argument("--mlflow-uri", default="http://localhost:5000")
    ap.add_argument("--model-dir", type=Path, default=Path(__file__).resolve().parent / "artifacts")
    ap.add_argument("--hmac-key", default="dev-only-hmac-key-change-me-0123456789")
    a = ap.parse_args(argv)
    out = asyncio.run(
        backfill(a.dsn, a.data, a.model_version, a.mlflow_uri, a.model_dir, a.hmac_key.encode())
    )
    sys.stdout.write(json.dumps(out) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
