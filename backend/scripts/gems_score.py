"""Score today's gems for the site. Needs data/gems (price history, from the gems-model
workflow's cache) and config/gem_model.pkl. Writes data/gems/latest.json.

Usage: uv run python scripts/gems_score.py
Skips cleanly (exit 0) when the price history or model is missing.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import date
from pathlib import Path

from eqr.app.serialize import clean
from eqr.gems.daily import extend, score
from eqr.gems.model import GemModel
from eqr.gems.panel import load, nse_factors, save
from eqr.listings import all_names
from eqr.pipeline import Context
from eqr.sources.bse import BseSource, bse_client

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    gems = ROOT / "data" / "gems"
    model = GemModel.load(ROOT / "config" / "gem_model.pkl")
    if model is None or not (gems / "panel.pkl.xz").exists():
        print("Gem model or price history not available yet; skipping")
        return 0
    t0 = time.time()
    ctx = Context()
    bse = bse_client(ctx.cache)
    panel = load(gems / "panel.pkl.xz")
    last_before = max(panel["day"])
    panel = extend(panel, ctx.client, bse, ctx.cache, date.today())
    factors_path = gems / "nse_factors.json"
    factors = {}
    if factors_path.exists():
        factors = {
            (k, date.fromisoformat(d)): f for k, d, f in json.loads(factors_path.read_text())
        }
    if max(panel["day"]) > last_before:
        factors.update(nse_factors(ctx.client, last_before, date.today()))
        factors_path.write_text(
            json.dumps([[k, d.isoformat(), f] for (k, d), f in factors.items()])
        )
        save(panel, gems / "panel.pkl.xz")

    nse_names, _ = all_names(ctx.client)
    names = {k: {"name": v, "ticker": k} for k, v in nse_names.items()}
    try:
        for code, info in BseSource(bse, ctx.cache).scrips().items():
            names[f"BSE:{code}"] = {
                "name": info["name"],
                "ticker": info["ticker"],
                "link": info["url"] or None,
            }
    except Exception as exc:  # noqa: BLE001 - names are labels only
        print(f"BSE names unavailable: {exc}")
    scan_rows = {}
    for f in ("latest.json", "current.json"):
        p = ROOT / "data" / "scan" / f
        if p.exists():
            for r in json.loads(p.read_text()).get("rows", []):
                scan_rows.setdefault(r.get("key", r["symbol"]), r)

    rows = score(panel, factors, model, names, scan_rows)
    test = model.meta.get("test", {})
    out = {
        "as_of": max(panel["day"]),
        "gain_bar": model.meta.get("gain_bar"),
        "crash_bar": model.meta.get("crash_bar"),
        "tested_on": model.meta.get("tested_on"),
        "test": {
            k: test.get(k)
            for k in (
                "months",
                "picks",
                "everything",
                "liquid_picks",
                "liquid_everything",
                "months_picks_hit_20pct_after_tax",
            )
        },
        "rows": rows,
    }
    (gems / "latest.json").write_text(json.dumps(clean(out)))
    print(f"Scored {len(rows)} gems for {out['as_of']} ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
