"""Generate the provisioned Grafana dashboards (SPEC §21) from compact panel specs.

`uv run python tools/gen_dashboards.py` rewrites infra/observability/grafana/dashboards/*.json.
Keeping the queries here (not in hand-edited JSON) makes them reviewable in a diff.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

OUT = Path(__file__).resolve().parents[1] / "infra/observability/grafana/dashboards"
DS = {"type": "prometheus", "uid": "prometheus"}

# (title, kind, unit, [(legend, expr)], width)
Panel = tuple[str, str, str, list[tuple[str, str]], int]

RATE5 = "[5m]"


def p95(selector: str, by: str = "") -> str:
    group = f"le{', ' + by if by else ''}"
    return (
        f"histogram_quantile(0.95, sum by ({group}) "
        f"(rate(http_request_duration_seconds_bucket{{{selector}}}{RATE5})))"
    )


DASHBOARDS: dict[str, tuple[str, list[Panel]]] = {
    "platform-overview": (
        "Platform overview (golden signals)",
        [
            ("Services up", "stat", "none", [("{{instance}}", "up")], 24),
            (
                "Requests per second by service",
                "timeseries",
                "reqps",
                [("{{service}}", f"sum by (service) (rate(http_requests_total{RATE5}))")],
                12,
            ),
            (
                "Error rate (5xx) by service",
                "timeseries",
                "percentunit",
                [
                    (
                        "{{service}}",
                        f'sum by (service) (rate(http_requests_total{{status=~"5.."}}{RATE5}))'
                        f" / clamp_min(sum by (service) (rate(http_requests_total{RATE5})), 1e-9)",
                    )
                ],
                12,
            ),
            (
                "Latency p95 by service",
                "timeseries",
                "s",
                [("{{service}}", p95("", "service"))],
                12,
            ),
            (
                "Slowest routes (p95)",
                "table",
                "s",
                [("", f"topk(10, {p95('', 'service, route')})")],
                12,
            ),
        ],
    ),
    "payments": (
        "Payments",
        [
            (
                "Transfers by status (per minute)",
                "timeseries",
                "short",
                [("{{type}} {{status}}", "sum by (type, status) (rate(transfers_total[5m])) * 60")],
                12,
            ),
            (
                "Completed value (₹ per minute)",
                "timeseries",
                "short",
                [("{{type}}", "sum by (type) (rate(transfer_value_minor_total[5m])) * 60 / 100")],
                12,
            ),
            (
                "Confirm latency p95 (target < 800 ms)",
                "timeseries",
                "s",
                [
                    (
                        "confirm",
                        p95('service="payments_core", route="/v1/transfers/{transfer_id}/confirm"'),
                    )
                ],
                12,
            ),
            (
                "Ledger journals posted (per minute)",
                "timeseries",
                "short",
                [("journals", "sum(rate(ledger_journals_posted_total[5m])) * 60")],
                12,
            ),
            (
                "Reconciliation breaks (latest run)",
                "stat",
                "none",
                [("breaks", "max(reconciliation_last_breaks)")],
                8,
            ),
            (
                "Open fraud alerts by priority",
                "stat",
                "none",
                [("{{priority}}", "sum by (priority) (alerts_open)")],
                8,
            ),
            (
                "SLA breaches (24 h)",
                "stat",
                "none",
                [("breaches", "sum(increase(sla_breaches_total[24h]))")],
                8,
            ),
        ],
    ),
    "risk-engine": (
        "Risk engine",
        [
            (
                "Scoring latency p99 (target < 150 ms)",
                "timeseries",
                "s",
                [
                    (
                        "p99",
                        "histogram_quantile(0.99, sum by (le) "
                        "(rate(risk_score_latency_seconds_bucket[5m])))",
                    )
                ],
                12,
            ),
            (
                "Decisions by band (per minute)",
                "timeseries",
                "short",
                [("{{band}}", "sum by (band) (rate(risk_band_total[5m])) * 60")],
                12,
            ),
            (
                "Fail-safe decisions (per minute)",
                "timeseries",
                "short",
                [("{{reason}}", "sum by (reason) (rate(risk_failsafe_decisions_total[5m])) * 60")],
                12,
            ),
            (
                "Circuit breaker open",
                "stat",
                "none",
                [("open", "max(risk_circuit_open)")],
                6,
            ),
            (
                "Shadow scores (per minute)",
                "stat",
                "short",
                [("shadow", "sum(rate(shadow_scores_total[5m])) * 60")],
                6,
            ),
            (
                "Feature drift (PSI, alert > 0.2)",
                "bargauge",
                "none",
                [("{{feature}}", "max by (feature) (feature_psi)")],
                12,
            ),
            ("Score drift (PSI)", "stat", "none", [("score", "max(score_psi)")], 12),
        ],
    ),
    "event-pipeline": (
        "Event pipeline",
        [
            (
                "Outbox lag (alert > 30 s)",
                "timeseries",
                "s",
                [("{{service}}", "max by (service) (outbox_lag_seconds)")],
                12,
            ),
            (
                "Outbox pending rows",
                "timeseries",
                "short",
                [("{{service}}", "max by (service) (outbox_pending_total)")],
                12,
            ),
            (
                "Published per second",
                "timeseries",
                "short",
                [("{{service}}", "sum by (service) (rate(outbox_published_total[5m]))")],
                12,
            ),
            (
                "Consumed per second by group",
                "timeseries",
                "short",
                [
                    (
                        "{{stream}} / {{group}}",
                        "sum by (stream, group) (rate(stream_messages_consumed_total[5m]))",
                    )
                ],
                12,
            ),
            (
                "Pending messages by group",
                "timeseries",
                "short",
                [("{{stream}} / {{group}}", "max by (stream, group) (stream_pending_messages)")],
                12,
            ),
            (
                "Dead-lettered (24 h)",
                "stat",
                "none",
                [
                    (
                        "{{stream}} / {{group}}",
                        "sum by (stream, group) (increase(dlq_messages_total[24h]))",
                    )
                ],
                12,
            ),
        ],
    ),
    "intelligence-assistant": (
        "Intelligence & assistant",
        [
            (
                "Recommendations served (per minute)",
                "timeseries",
                "short",
                [("{{source}}", "sum by (source) (rate(recommendations_served_total[5m])) * 60")],
                12,
            ),
            (
                "Recommendations latency p95 (target < 300 ms)",
                "timeseries",
                "s",
                [("p95", p95('service="intelligence", route="/v1/recommendations"'))],
                12,
            ),
            (
                "Collected events per second",
                "timeseries",
                "short",
                [("events", "sum(rate(intel_collect_events_total[5m]))")],
                12,
            ),
            (
                "Assistant turns by outcome (per hour)",
                "timeseries",
                "short",
                [("{{outcome}}", "sum by (outcome) (rate(assistant_turns_total[1h])) * 3600")],
                12,
            ),
            (
                "Assistant answer p95 (target < 8 s)",
                "timeseries",
                "s",
                [
                    (
                        "p95",
                        "histogram_quantile(0.95, sum by (le) "
                        "(rate(assistant_latency_seconds_bucket[15m])))",
                    )
                ],
                8,
            ),
            (
                "Guardrail triggers by type (24 h)",
                "bargauge",
                "none",
                [("{{type}}", "sum by (type) (increase(assistant_guardrail_triggers_total[24h]))")],
                8,
            ),
            (
                "LLM tokens (per hour)",
                "timeseries",
                "short",
                [("{{direction}}", "sum by (direction) (rate(llm_tokens_total[1h])) * 3600")],
                8,
            ),
        ],
    ),
}


def panel(i: int, spec: Panel, x: int, y: int) -> dict[str, Any]:
    title, kind, unit, targets, w = spec
    return {
        "id": i + 1,
        "title": title,
        "type": kind,
        "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": 8},
        "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
        "options": {"legend": {"displayMode": "list", "placement": "bottom"}},
        "targets": [
            {
                "refId": chr(65 + j),
                "datasource": DS,
                "expr": expr,
                "legendFormat": legend,
                **({"format": "table", "instant": True} if kind == "table" else {}),
            }
            for j, (legend, expr) in enumerate(targets)
        ],
    }


def dashboard(uid: str, title: str, panels: list[Panel]) -> dict[str, Any]:
    out, x, y = [], 0, 0
    for i, spec in enumerate(panels):
        if x + spec[4] > 24:
            x, y = 0, y + 8
        out.append(panel(i, spec, x, y))
        x += spec[4]
    return {
        "uid": f"pbip-{uid}",
        "title": title,
        "tags": ["aurora", "pbip"],
        "timezone": "Asia/Kolkata",
        "schemaVersion": 39,
        "refresh": "30s",
        "time": {"from": "now-6h", "to": "now"},
        "panels": out,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for uid, (title, panels) in DASHBOARDS.items():
        path = OUT / f"{uid}.json"
        path.write_text(json.dumps(dashboard(uid, title, panels), indent=2) + "\n", "utf-8")
        sys.stdout.write(f"wrote {path.relative_to(OUT.parents[3])}\n")


if __name__ == "__main__":
    main()
