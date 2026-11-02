"""Write generated tables to Parquet and compute a content digest for determinism checks."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import polars as pl


def to_frames(tables: dict[str, list[dict[str, Any]]]) -> dict[str, pl.DataFrame]:
    frames: dict[str, pl.DataFrame] = {}
    for name, rows in tables.items():
        frames[name] = pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()
    return frames


def write_tables(frames: dict[str, pl.DataFrame], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for name, df in frames.items():
        df.write_parquet(out / f"{name}.parquet")


def digest(tables: dict[str, list[dict[str, Any]]]) -> str:
    """SHA-256 over every row in every table (order-sensitive), independent of file format."""
    h = hashlib.sha256()
    for name in sorted(tables):
        h.update(name.encode())
        for row in tables[name]:
            h.update(json.dumps(row, sort_keys=True, default=str).encode())
    return h.hexdigest()


def summary(tables: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    transfers = tables.get("transfers", [])
    payee_transfers = [t for t in transfers if t["payee_id"]]
    fraud = [t for t in transfers if t["is_fraud"]]
    by_scenario: dict[str, int] = {}
    for t in fraud:
        by_scenario[t["scenario"]] = by_scenario.get(t["scenario"], 0) + 1
    return {
        "rows": {k: len(v) for k, v in tables.items()},
        "payee_transfers": len(payee_transfers),
        "fraud_transfers": len(fraud),
        "fraud_rate": round(len(fraud) / max(1, len(payee_transfers)), 4),
        "subtle_share": round(sum(1 for t in fraud if t["subtle"]) / max(1, len(fraud)), 3),
        "fraud_by_scenario": dict(sorted(by_scenario.items())),
    }
