"""Download and assemble five years of daily prices for every listed company.

Usage: uv run python scripts/build_panel.py [--start 2021-11-01] [--end today]
       [--chunk 3/8 --out DIR]   one slice of the dates (parallel jobs); join with merge_panel.py
Writes data/gems/panel.pkl.xz and data/gems/nse_factors.json. Raw files are cached, so a
re-run only fetches days it does not have.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from eqr.gems.panel import build_panel, nse_factors, save
from eqr.pipeline import Context
from eqr.sources.bse import bse_client

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2021-11-01")
    ap.add_argument("--end", default=date.today().isoformat())
    ap.add_argument("--chunk", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    start, end = date.fromisoformat(a.start), date.fromisoformat(a.end)
    if a.chunk:
        i, n = (int(x) for x in a.chunk.split("/"))
        span = (end - start).days + 1
        lo = start + timedelta(days=span * i // n)
        hi = start + timedelta(days=span * (i + 1) // n - 1)
        start, end = lo, hi
    ctx = Context()
    t0 = time.time()
    df = build_panel(ctx.client, bse_client(ctx.cache), ctx.cache, start, end, progress=True)
    if a.out:  # one slice: no factors (fetched once when the slices are joined)
        save(df, Path(a.out) / f"panel-{start}.pkl.xz")
        print(
            f"{start}..{end}: {df['day'].nunique()} days, {len(df):,} rows, {(time.time() - t0) / 60:.0f} min"
        )
        return 0
    out = ROOT / "data" / "gems"
    save(df, out / "panel.pkl.xz")
    factors = nse_factors(ctx.client, start, end)
    (out / "nse_factors.json").write_text(
        json.dumps([[k, d.isoformat(), f] for (k, d), f in factors.items()])
    )
    print(
        f"{df['day'].nunique()} days, {df['key'].nunique():,} securities, {len(df):,} rows, "
        f"{len(factors)} NSE split/bonus events, {(time.time() - t0) / 60:.0f} min"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
