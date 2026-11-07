"""Write apps/web/e2e/.fixtures.json for the Playwright journeys (`make e2e` runs this first).

Account numbers are encrypted at rest, so the journeys take them from the generated synthetic
dataset (data/out, gitignored): for each demo customer, other customers' Aurora accounts (for
internal payees) and active external accounts that are not already their payees.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "out"
OUT = ROOT / "apps" / "web" / "e2e" / ".fixtures.json"
DEMO = ["asha.verma", "rahul.mehta", "meera.iyer", "vikram.singh", "priya.nair", "arjun.rao"]
AURORA = "AURA0000001"


def main() -> int:
    customers = pl.read_parquet(DATA / "customers.parquet")
    accounts = pl.read_parquet(DATA / "accounts.parquet")
    external = pl.read_parquet(DATA / "external_accounts.parquet").filter(
        (pl.col("status") == "ACTIVE") & ~pl.col("is_mule")
    )
    payees = pl.read_parquet(DATA / "payees.parquet")
    by_user = {c["username"]: c for c in customers.iter_rows(named=True)}
    out: dict[str, object] = {}
    for user in DEMO:
        c = by_user[user]
        cid = c["customer_id"]
        existing = set(payees.filter(pl.col("customer_id") == cid)["account_number"].to_list())
        others = (
            accounts.join(customers.select("customer_id", "display_name"), on="customer_id")
            .filter((pl.col("customer_id") != cid) & ~pl.col("account_number").is_in(existing))
            .sort("account_number")
            .head(60)
        )
        ext = (
            external.filter(~pl.col("account_number").is_in(existing))
            .sort("account_number")
            .head(60)
        )
        mine = payees.filter((pl.col("customer_id") == cid) & ~pl.col("is_internal"))
        out[user] = {
            "display_name": c["display_name"],
            "internal": [
                {
                    "name": r["display_name"],
                    "account_number": r["account_number"],
                    "bank_code": AURORA,
                }
                for r in others.iter_rows(named=True)
            ],
            "external": [
                {
                    "name": r["holder_name"],
                    "account_number": r["account_number"],
                    "bank_code": r["bank_code"],
                }
                for r in ext.iter_rows(named=True)
            ],
            "external_payee_names": sorted(set(mine["display_name"].to_list())),
        }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    sys.stdout.write(f"wrote {OUT.relative_to(ROOT)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
