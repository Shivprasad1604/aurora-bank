"""Offline recommendation evaluation (SPEC 15, UC12-AC3).

Rebuilds every customer's behaviour profile from the generated parquet files with the same
domain functions the service uses, runs the production pipeline (`recommend`), and compares
it with a popularity baseline against the synthetic adoption labels.

Protocol: customers are split 50/50 with a fixed seed. Popularity is learned on the train half
(adoption rate per product among customers who did not hold it); both rankers are scored on the
test half. Metrics: precision@3, recall@5 and catalogue coverage.

uv run python -m recommendations.evaluate --data ../data/out --report ../docs/testing/reco-eval.md
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml
from intelligence.domain.investing import QUESTIONS, investable_surplus, score_answers
from intelligence.domain.profile import MonthAgg, build_profile
from intelligence.domain.recommend import (
    Customer,
    recommend,
    segment_affinity,
    with_affinity_weight,
)
from intelligence.infrastructure import segmentation
from pbip_common.categories import default_categoriser

ROOT = Path(__file__).resolve().parents[2]
EXCLUDED_INCOME = ("Transfers", "Refunds")
EXCLUDED_SPEND = ("Transfers", "Investments")


@dataclass(frozen=True)
class Result:
    customers: int
    test_customers: int
    model: dict[str, float]
    baseline: dict[str, float]
    popularity: list[tuple[str, float]]
    affinity_weight: float
    grid: dict[float, float]

    @property
    def beats_baseline(self) -> bool:
        return self.model["precision@3"] > self.baseline["precision@3"]


def load_products(path: Path) -> list[dict[str, Any]]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        {**p, "status": "ACTIVE", "eligibility": p.get("eligibility") or {}}
        for p in doc["products"]
    ]


def _months(txns: pl.DataFrame) -> dict[str, tuple[list[MonthAgg], int]]:
    cat = default_categoriser()
    t = txns.with_columns(
        pl.struct(["merchant_code", "channel"])
        .map_elements(
            lambda r: cat.categorise(r["merchant_code"], r["channel"]), return_dtype=pl.String
        )
        .alias("category"),
        (pl.col("occurred_at") + pl.duration(hours=5, minutes=30)).dt.truncate("1mo").alias("m"),
    ).sort("occurred_at")
    out: dict[str, tuple[list[MonthAgg], int]] = {}
    for (cid,), g in t.group_by(["customer_id"], maintain_order=True):
        months: list[MonthAgg] = []
        for (_,), mg in g.group_by(["m"], maintain_order=True):
            cr, dr = mg.filter(pl.col("direction") == "CR"), mg.filter(pl.col("direction") == "DR")
            spend_rows = dr.filter(~pl.col("category").is_in(EXCLUDED_SPEND))
            by_cat = dict(
                spend_rows.group_by("category").agg(pl.col("amount_minor").sum()).iter_rows()
            )
            months.append(
                MonthAgg(
                    income=int(
                        cr.filter(~pl.col("category").is_in(EXCLUDED_INCOME))["amount_minor"].sum()
                    ),
                    salary_like=int(
                        cr.filter(pl.col("category") == "Salary")["amount_minor"].sum()
                    ),
                    spend=int(spend_rows["amount_minor"].sum()),
                    emi=int(dr.filter(pl.col("category") == "EMI")["amount_minor"].sum()),
                    by_category={str(k): int(v) for k, v in by_cat.items()},
                    end_balance=int(mg["balance_after_minor"][-1]),
                )
            )
        last = g.group_by("account_id").agg(pl.col("balance_after_minor").last())
        out[str(cid)] = (months, int(last["balance_after_minor"].sum()))
    return out


def build_customers(
    data: Path, products: list[dict[str, Any]]
) -> tuple[list[Customer], dict[str, set[str]]]:
    customers = pl.read_parquet(data / "customers.parquet")
    txns = pl.read_parquet(data / "transactions.parquet")
    clicks = pl.read_parquet(data / "clickstream.parquet")
    holdings = pl.read_parquet(data / "product_holdings.parquet")
    risk = pl.read_parquet(data / "risk_profiles.parquet")
    labels = pl.read_parquet(data / "adoption_labels.parquet")
    end = txns["occurred_at"].max()
    assert isinstance(end, datetime)
    recent = clicks.filter(pl.col("occurred_at") >= end - timedelta(days=30))
    sessions = dict(recent.group_by("customer_id").agg(pl.col("session_id").n_unique()).iter_rows())
    views: dict[str, dict[str, int]] = defaultdict(dict)
    for cid, pid, n in (
        recent.filter(pl.col("event_name") == "product_view")
        .group_by(["customer_id", "product_id"])
        .len()
        .iter_rows()
    ):
        views[cid][pid] = int(n)
    held: dict[str, set[str]] = defaultdict(set)
    for cid, pid in holdings.select("customer_id", "product_code").iter_rows():
        held[cid].add(pid)
    ids = [str(q["id"]) for q in QUESTIONS]
    risk_cat = {
        r["customer_id"]: score_answers(
            dict(zip(ids, (a - 1 for a in r["answers"]), strict=True))
        ).category
        for r in risk.iter_rows(named=True)
    }
    months = _months(txns)
    profiles = {}
    for c in customers.iter_rows(named=True):
        m, bal = months.get(c["customer_id"], ([], 0))
        profiles[c["customer_id"]] = build_profile(
            m, bal, int(sessions.get(c["customer_id"], 0)), views.get(c["customer_id"], {})
        )
    # Segment exactly as the nightly job does.
    rows = []
    for cid, p in profiles.items():
        rows.append(
            segmentation.features(
                {
                    "spend_by_category": p.spend_by_category,
                    "monthly_income_minor": p.monthly_income_minor,
                    "monthly_spend_minor": p.monthly_spend_minor,
                    "savings_rate": p.savings_rate,
                    "engagement_score": p.engagement_score,
                    "extras": {"txn_per_month": 0, "recency_days": 0, "investments_minor": 0},
                }
            )
        )
        _ = cid
    seg = segmentation.fit(rows)
    seg_of = dict(zip(profiles, seg.labels, strict=True))
    today = end.date()
    out: list[Customer] = []
    for c in customers.iter_rows(named=True):
        p = profiles[c["customer_id"]]
        dob = datetime.fromisoformat(c["dob"]).date()
        age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        out.append(
            Customer(
                customer_id=c["customer_id"],
                age=age,
                employment_type=c["employment_type"],
                income_band=c["income_band"],
                monthly_income_minor=p.monthly_income_minor,
                income_regularity=p.income_regularity,
                savings_rate=p.savings_rate,
                idle_balance_minor=p.idle_balance_minor,
                existing_emis_minor=p.existing_emis_minor,
                salary_credits=p.salary_credits,
                surplus_minor=investable_surplus(
                    p.monthly_income, p.monthly_spend, p.idle_balance_minor
                ),
                segment_code=seg_of[c["customer_id"]],
                risk_category=risk_cat.get(c["customer_id"]),
                product_views=views.get(c["customer_id"], {}),
                held=held[c["customer_id"]],
            )
        )
    adopted: dict[str, set[str]] = defaultdict(set)
    for cid, pid, a in labels.iter_rows():
        if a:
            adopted[cid].add(pid)
    _ = products
    return out, adopted


def _metrics(
    ranked: dict[str, list[str]], adopted: dict[str, set[str]], n_products: int
) -> dict[str, float]:
    p3, r5 = [], []
    shown: set[str] = set()
    for cid, recs in ranked.items():
        shown.update(recs[:5])
        truth = adopted.get(cid, set())
        if not truth:
            continue
        p3.append(len(set(recs[:3]) & truth) / 3)
        r5.append(len(set(recs[:5]) & truth) / len(truth))
    return {
        "precision@3": round(float(np.mean(p3)), 4) if p3 else 0.0,
        "recall@5": round(float(np.mean(r5)), 4) if r5 else 0.0,
        "coverage": round(len(shown) / n_products, 4),
        "evaluated_customers": float(len(p3)),
    }


def evaluate(data: Path, catalogue: Path | None = None, seed: int = 7) -> Result:
    products = load_products(catalogue or ROOT / "data/products/catalogue.yaml")
    customers, adopted = build_customers(data, products)
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(customers))
    half = len(customers) // 2
    train = [customers[i] for i in order[:half]]
    test = [customers[i] for i in order[half:]]
    counts: dict[str, list[int]] = {p["id"]: [0, 0] for p in products}
    for c in train:
        for p in products:
            if p["id"] not in c.held:
                counts[p["id"]][1] += 1
                counts[p["id"]][0] += p["id"] in adopted.get(c.customer_id, set())
    popularity = sorted(
        ((pid, a / n if n else 0.0) for pid, (a, n) in counts.items()), key=lambda x: (-x[1], x[0])
    )
    # Segment affinity is learned on the train half only: adoption (held or adopted) per
    # segment and product — the production analogue is v_product_affinity.
    seg_counts: dict[str, dict[str, list[int]]] = defaultdict(
        lambda: {p["id"]: [0, 0] for p in products}
    )
    for c in train:
        positives = c.held | adopted.get(c.customer_id, set())
        for p in products:
            cell = seg_counts[c.segment_code or ""][p["id"]]
            cell[1] += 1
            cell[0] += p["id"] in positives
    learned = segment_affinity(
        {
            seg: {pid: a / n if n else 0.0 for pid, (a, n) in cells.items()}
            for seg, cells in seg_counts.items()
        }
    )
    for c in customers:
        c.affinity = learned.get(c.segment_code or "", {})
    now = datetime.now(UTC)

    def ranked(group: list[Customer], w: float) -> dict[str, list[str]]:
        weights = with_affinity_weight(w)
        return {
            c.customer_id: [r.product_id for r in recommend(products, c, now, weights)]
            for c in group
        }

    # The affinity weight is chosen on the train half; the test half is never consulted.
    grid = {
        w: _metrics(ranked(train, w), adopted, len(products))["precision@3"]
        for w in (0.15, 0.3, 0.45, 0.6, 0.75, 0.9)
    }
    best = max(grid, key=lambda w: (grid[w], -w))
    model = ranked(test, best)
    base = {c.customer_id: [pid for pid, _ in popularity if pid not in c.held][:5] for c in test}
    return Result(
        len(customers),
        len(test),
        _metrics(model, adopted, len(products)),
        _metrics(base, adopted, len(products)),
        popularity,
        best,
        grid,
    )


def report(res: Result, data: Path) -> str:
    lines = [
        "# Recommendation offline evaluation (UC12-AC3)",
        "",
        "Generated by `ml/recommendations/evaluate.py` from the synthetic dataset "
        f"(`{data.as_posix()}`, {res.customers} customers; 50/50 split, seed 7; "
        f"{res.test_customers} test customers). Labels are the generator's synthetic adoption "
        "labels (20% label noise).",
        "",
        "| Ranker | precision@3 | recall@5 | coverage | customers with ≥1 adoption |",
        "|---|---|---|---|---|",
    ]
    for name, m in (
        ("Aurora pipeline (eligibility → suitability → score → rules)", res.model),
        ("Popularity baseline (train-half adoption rate)", res.baseline),
    ):
        lines.append(
            f"| {name} | {m['precision@3']:.4f} | {m['recall@5']:.4f} | "
            f"{m['coverage']:.2f} | {int(m['evaluated_customers'])} |"
        )
    lines += [
        "",
        f"**Result:** precision@3 {'beats' if res.beats_baseline else 'does NOT beat'} the "
        "popularity baseline.",
        "",
        "Notes: the pipeline must respect eligibility and suitability, so it cannot recommend "
        "some popular products (for example equity funds to customers without a risk "
        "profile) that the baseline ranks highly; recall@5 and coverage show that trade-off.",
        "",
        f"Segment-affinity weight chosen on the train half: **{res.affinity_weight}** "
        "(train precision@3 by weight: "
        + ", ".join(f"{w}: {v:.4f}" for w, v in res.grid.items())
        + ").",
        "",
        "Top popularity ranks: " + ", ".join(f"{p} ({r:.2f})" for p, r in res.popularity[:6]),
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reco-eval")
    ap.add_argument("--data", type=Path, default=ROOT / "data/out")
    ap.add_argument("--report", type=Path, default=ROOT / "docs/testing/reco-eval.md")
    args = ap.parse_args(argv)
    res = evaluate(args.data)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        report(
            res,
            args.data.relative_to(ROOT)
            if args.data.is_absolute() and ROOT in args.data.parents
            else args.data,
        ),
        encoding="utf-8",
        newline="\n",
    )
    sys.stdout.write(f"model={res.model} baseline={res.baseline}\n")
    return 0 if res.beats_baseline else 1


if __name__ == "__main__":
    raise SystemExit(main())
