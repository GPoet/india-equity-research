"""Fit the gem model on earlier years and judge it on later years it never saw.

Usage: uv run python scripts/gems_fit.py [--split 2025-01-01]
Needs data/gems/panel.pkl.xz (scripts/build_panel.py). Writes config/gem_model.pkl (refit on
all years, for daily use) and data/gems/eval.json (the honest test).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

from eqr.gems.features import build
from eqr.gems.model import GAIN_BAR, evaluate, fit
from eqr.gems.panel import load

ROOT = Path(__file__).resolve().parent.parent


def pct(x: float) -> str:
    return f"{x:+.1%}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="2025-01-01")
    split = date.fromisoformat(ap.parse_args().split)
    t0 = time.time()
    gems = ROOT / "data" / "gems"
    panel = load(gems / "panel.pkl.xz")
    factors = {
        (k, date.fromisoformat(d)): f
        for k, d, f in json.loads((gems / "nse_factors.json").read_text())
    }
    feats = build(panel, factors)
    print(
        f"{len(feats):,} stock-months from {feats['day'].min()} to {feats['day'].max()} ({time.time() - t0:.0f}s)"
    )
    train, test = feats[feats["day"] < split], feats[feats["day"] >= split]
    model = fit(train)
    result = evaluate(model, test)
    p, e = result["picks"], result["everything"]
    print(
        f"\nHeld-out test {split} on, {result['months']} months. Bar: +{GAIN_BAR:.1%} gross in a quarter = 20% after tax and costs."
    )
    print(
        f"  Top 20 picks a month: hit the bar {p['hit_rate']:.0%}, crashed 20%+ {p['crash_rate']:.0%}, "
        f"average after tax {pct(p['mean_after_tax'])}, median {pct(p['median_after_tax'])} (n={p['n']})"
    )
    print(
        f"  Every eligible stock: hit the bar {e['hit_rate']:.0%}, crashed {e['crash_rate']:.0%}, "
        f"average after tax {pct(e['mean_after_tax'])}, median {pct(e['median_after_tax'])} (n={e['n']})"
    )
    print(
        f"  Months where the 20 picks together made 20%+ after tax: {result['months_picks_hit_20pct_after_tax']} of {len(result['pick_month_after_tax'])}"
    )
    final = fit(feats)  # same recipe, all years, for daily use
    final.meta.update({"tested_on": f"{split} on", "test": result})
    final.save(ROOT / "config" / "gem_model.pkl")
    (gems / "eval.json").write_text(json.dumps(result, indent=2, default=str))
    print(f"\nSaved config/gem_model.pkl ({(time.time() - t0) / 60:.1f} min)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
