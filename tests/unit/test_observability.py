"""Observability config stays consistent: every alert has a runbook, dashboards match their
generator, and every metric a dashboard or alert queries is defined somewhere in the code."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
OBS = ROOT / "infra/observability"

# Defined by libraries/exporters rather than our code.
EXTERNAL = {"up", "http_requests_total", "http_request_duration_seconds"}
SUFFIXES = ("_bucket", "_count", "_sum")


def _alerts() -> list[dict[str, object]]:
    rules = yaml.safe_load((OBS / "alert-rules.yml").read_text("utf-8"))
    return [r for g in rules["groups"] for r in g["rules"]]


def _generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "gen_dashboards", ROOT / "tools/gen_dashboards.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_alert_links_an_existing_runbook() -> None:
    alerts = _alerts()
    assert len(alerts) == 9  # SPEC §21
    for a in alerts:
        url = str(a["annotations"]["runbook_url"])  # type: ignore[index]
        assert (ROOT / url).is_file(), f"{a['alert']}: missing {url}"


def test_dashboards_match_generator() -> None:
    gen = _generator()
    for uid, (title, panels) in gen.DASHBOARDS.items():
        on_disk = json.loads((OBS / "grafana/dashboards" / f"{uid}.json").read_text("utf-8"))
        assert on_disk == gen.dashboard(uid, title, panels), (
            f"{uid}.json is stale: run `uv run python tools/gen_dashboards.py`"
        )


def test_queried_metrics_exist_in_code() -> None:
    code = "\n".join(
        p.read_text("utf-8")
        for base in ("libs", "services")
        for p in (ROOT / base).rglob("*.py")
        if "tests" not in p.parts
    )
    defined = set(re.findall(r'(?:Counter|Gauge|Histogram)\(\s*"([a-z_]+)"', code)) | EXTERNAL
    gen = _generator()
    exprs = [str(a["expr"]) for a in _alerts()] + [
        expr for _, panels in gen.DASHBOARDS.values() for p in panels for _, expr in p[3]
    ]
    functions = {
        "rate",
        "sum",
        "max",
        "increase",
        "histogram_quantile",
        "clamp_min",
        "topk",
        "by",
        "or",
    }
    used = set()
    for e in exprs:
        e = re.sub(r"\{[^}]*\}", "", e)  # drop label matchers
        e = re.sub(r"\[[^\]]*\]", "", e)  # drop ranges
        # Metric names all contain "_"; grouping labels (service, le, band, …) do not.
        for name in re.findall(r"\b[a-z][a-z0-9_]*\b", e):
            if name not in functions and "_" in name:
                base = next((name[: -len(s)] for s in SUFFIXES if name.endswith(s)), name)
                used.add(base)
    missing = sorted(used - defined)
    assert not missing, f"queried but never defined: {missing}"
