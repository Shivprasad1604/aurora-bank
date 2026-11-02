"""Fraud training: gates (UC09-AC5), model artefact round trip, full-engine fixtures (UC09-AC1).

The full-data test generates the 1,000-customer / 6-month dataset (≈ 1.5 min) and trains on it,
exactly as `make train-fraud` does.
"""

import asyncio
import json
from pathlib import Path

import numpy as np
import pytest
from fraud import train as train_mod
from pbip_features import InMemoryStore, compute_features
from pbip_features.replay import FIXTURE_ACCOUNT, replay_fixture
from pbip_generator.core import GenConfig, Generator
from pbip_generator.io import to_frames, write_tables
from risk_engine.domain.rules import DEFAULT_RULES, Rule
from risk_engine.domain.scoring import BANDS, band_for, combine, run_rules
from risk_engine.infrastructure.models import FraudModel, columns

FIXTURES = sorted(
    (Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "fraud_scenarios").glob("*.json")
)
RULES = [Rule(id=r["rule_key"], **r) for r in DEFAULT_RULES]


@pytest.fixture(scope="module")
def full(tmp_path_factory: pytest.TempPathFactory) -> dict:
    data = tmp_path_factory.mktemp("full")
    write_tables(to_frames(Generator(GenConfig(customers=1000, months=6, seed=42)).run()), data)
    out = tmp_path_factory.mktemp("artifacts")
    card = out / "model_card.md"
    report = train_mod.train(data, out_dir=out, card=card)
    return {
        "report": report,
        "dir": out / report["version"] if report["version"] else None,
        "card": card,
    }


@pytest.mark.ac("UC09-AC5")
@pytest.mark.slow
def test_full_training_meets_gates_and_reports(full: dict) -> None:
    r = full["report"]
    m = r["metrics"]
    assert r["passed"] and r["version"]
    assert m["recall_at_fpr_2pct"] >= 0.80
    assert m["fpr_at_2pct_threshold"] <= 0.02
    # time-based split: test strictly after validation strictly after train
    assert r["split"]["test"] > 0 and r["split"]["fraud_test"] > 0
    assert m["pr_auc"] > r["baselines"]["rules_only"]["pr_auc"]
    assert m["pr_auc"] > r["baselines"]["isolation_forest"]["pr_auc"]
    assert m["predict_latency_p99_ms"] < 20
    card = full["card"].read_text(encoding="utf-8")
    for section in ("Test-set metrics", "Baselines", "Fairness", "Operating threshold"):
        assert section in card


@pytest.mark.ac("UC09-AC1")
@pytest.mark.slow
@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: p.stem)
def test_full_engine_fixture_bands(full: dict, path: Path) -> None:
    model = FraudModel.load(full["dir"])
    fx = json.loads(path.read_text(encoding="utf-8"))

    async def features() -> dict:
        s = InMemoryStore()
        ctx = await replay_fixture(s, fx)
        return compute_features(
            await s.load("fixture-customer", FIXTURE_ACCOUNT, ctx.payee_id, ctx.at), ctx
        )

    f = asyncio.run(features())
    rules = run_rules(RULES, f)
    ml, ml_reasons = model.score(f)
    band = band_for(combine(rules.rule_score, rules.floor_band, ml))
    rules_band = band_for(combine(rules.rule_score, rules.floor_band, None))
    assert band == fx["expected"]["band"], (ml, rules.rule_score)
    assert BANDS.index(band) >= BANDS.index(rules_band)  # the model never weakens (ADR 0007)
    from risk_engine.domain.scoring import reasons

    codes = {r["code"] for r in reasons(rules, f, ml_reasons)}
    assert codes & set(fx["expected"]["reason_codes_any"]) or any(
        c.startswith("ML_") for c in codes
    )


def test_gates_block_registration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "small"
    write_tables(to_frames(Generator(GenConfig(customers=150, months=2, seed=5)).run()), data)
    monkeypatch.setattr(train_mod, "RELAXED_RECALL_AT_FPR2", 1.01)  # impossible gate
    report = train_mod.train(data, relaxed=True, out_dir=tmp_path / "a", card=tmp_path / "c.md")
    assert report["passed"] is False and report["version"] is None
    assert not (tmp_path / "a").exists()  # nothing registered or saved
    assert "FAILED" in (tmp_path / "c.md").read_text(encoding="utf-8")
    assert train_mod.main(["--data", str(data), "--relaxed", "--card", str(tmp_path / "d.md")]) == 1


def test_time_split_order() -> None:
    day = 86400
    ts = np.array([1_780_000_000 + i * day for i in range(180)], dtype=float)
    sp = train_mod.time_split(ts)
    assert ts[sp.train].max() < ts[sp.valid].min() <= ts[sp.valid].max() < ts[sp.test].min()


def test_model_roundtrip_and_encoding_guard(full: dict, tmp_path: Path) -> None:
    m = FraudModel.load(full["dir"])
    m.save(tmp_path / "copy")
    again = FraudModel.load(tmp_path / "copy")
    f = {
        "amount_minor": 50_000_00,
        "new_device_24h": True,
        "is_first_transfer_to_payee": True,
        "payee_name_check_result": "NO_MATCH",
        "transfer_type": "EXTERNAL",
    }
    assert m.score(f) == again.score(f)
    meta = json.loads((tmp_path / "copy" / "meta.json").read_text())
    meta["columns"] = [*columns(), "extra"]
    (tmp_path / "copy" / "meta.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="different feature encoding"):
        FraudModel.load(tmp_path / "copy")


@pytest.mark.ac("UC10-AC5")
def test_retraining_uses_analyst_labels(tmp_path: Path) -> None:
    import polars as pl

    data = tmp_path / "small"
    write_tables(to_frames(Generator(GenConfig(customers=150, months=2, seed=9)).run()), data)
    transfers = pl.read_parquet(data / "transfers.parquet").filter(
        pl.col("payee_id").is_not_null() & ~pl.col("is_fraud")
    )
    flipped = dict.fromkeys(transfers["transfer_id"].head(25).to_list(), "SCAM_APP")
    base = train_mod.train(data, relaxed=True, out_dir=tmp_path / "a", card=tmp_path / "a.md")
    with_labels = train_mod.train(
        data, relaxed=True, out_dir=tmp_path / "b", card=tmp_path / "b.md", label_overrides=flipped
    )
    total = lambda r: sum(r["split"][k] for k in ("fraud_train", "fraud_valid", "fraud_test"))  # noqa: E731
    assert total(with_labels) == total(base) + 25
