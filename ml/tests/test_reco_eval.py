"""Offline recommendation evaluation (UC12-AC3) and segmentation report (UC11-AC3)."""

from pathlib import Path

import pytest
from pbip_generator.core import GenConfig, Generator
from pbip_generator.io import to_frames, write_tables
from recommendations import evaluate as reco
from segmentation import train as seg


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("reco")
    write_tables(to_frames(Generator(GenConfig(customers=1000, months=3, seed=42)).run()), out)
    return out


@pytest.mark.slow
@pytest.mark.ac("UC12-AC3")
def test_precision_at_3_beats_popularity_baseline(data: Path, tmp_path: Path) -> None:
    res = reco.evaluate(data)
    assert res.model["evaluated_customers"] > 100
    assert res.beats_baseline, (res.model, res.baseline)
    assert res.model["coverage"] > res.baseline["coverage"]
    text = reco.report(res, data)
    assert "beats" in text and "does NOT" not in text


def test_committed_report_records_a_win() -> None:
    report = Path(__file__).resolve().parents[2] / "docs" / "testing" / "reco-eval.md"
    text = report.read_text(encoding="utf-8")
    assert "precision@3 beats the popularity baseline" in text


@pytest.mark.slow
@pytest.mark.ac("UC11-AC3")
def test_segmentation_report(data: Path, tmp_path: Path) -> None:
    out = seg.run(data, tmp_path / "segments.md")
    assert 4 <= out.k <= 6
    assert out.silhouette >= 0.25
    assert len({s["code"] for s in out.segments}) == out.k
    assert seg.run(data, tmp_path / "again.md").labels == out.labels
