"""Join the price-history slices into one table and fetch NSE's split/bonus history.

Usage: uv run python scripts/merge_panel.py DIR [--start 2021-11-01]
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from eqr.gems.panel import load, nse_factors, save
from eqr.pipeline import Context

ROOT = Path(__file__).resolve().parent.parent


def main(args: list[str]) -> int:
    parts = sorted(Path(args[0]).rglob("panel-*.pkl.xz"))
    if not parts:
        print("No slices found")
        return 1
    df = pd.concat([load(p) for p in parts], ignore_index=True)
    for col in ("key", "series", "isin", "exchange"):
        df[col] = df[col].astype(str).astype("category")
    df = df.drop_duplicates(["day", "key"])
    out = ROOT / "data" / "gems"
    save(df, out / "panel.pkl.xz")
    start = min(df["day"])
    factors = nse_factors(Context().client, start, date.today())
    (out / "nse_factors.json").write_text(
        json.dumps([[k, d.isoformat(), f] for (k, d), f in factors.items()])
    )
    print(
        f"{len(parts)} slices: {df['day'].nunique()} days, {df['key'].nunique():,} securities, "
        f"{len(df):,} rows, {len(factors)} NSE split/bonus events"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
