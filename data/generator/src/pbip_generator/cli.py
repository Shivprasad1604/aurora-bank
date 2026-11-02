"""`pbip-gen` command line.

Examples:
    uv run pbip-gen --customers 1000 --months 6 --seed 42 --out data/out/
    uv run pbip-gen --small --out data/out-small/
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from pbip_generator.core import GenConfig, Generator
from pbip_generator.fixtures import write_fixtures
from pbip_generator.io import digest, summary, to_frames, write_tables


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="pbip-gen", description="Generate synthetic Aurora Bank data")
    ap.add_argument("--customers", type=int, default=1000)
    ap.add_argument("--months", type=int, default=6)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--small", action="store_true", help="150 customers, 2 months (tests/CI)")
    ap.add_argument("--out", type=Path, default=Path("data/out"))
    ap.add_argument("--fixtures", type=Path, default=Path("tests/fixtures/fraud_scenarios"))
    args = ap.parse_args(argv)

    cfg = (
        GenConfig.small(args.seed)
        if args.small
        else GenConfig(args.customers, args.months, args.seed)
    )
    if not 1 <= cfg.months <= 12:
        ap.error("--months must be between 1 and 12")
    started = time.perf_counter()
    tables = Generator(cfg).run()
    write_tables(to_frames(tables), args.out)
    write_fixtures(args.fixtures)
    info = summary(tables)
    info["digest"] = digest(tables)
    info["seconds"] = round(time.perf_counter() - started, 1)
    (args.out / "manifest.json").write_text(json.dumps({"config": cfg.__dict__, **info}, indent=2))
    sys.stdout.write(json.dumps(info, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
