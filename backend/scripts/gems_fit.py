"""Fit the gem model on earlier years and judge it on later years it never saw.

Usage: uv run python scripts/gems_fit.py [--split 2025-01-01] [--valid 2024-01-01] [--no-fetch]
Needs data/gems/panel.pkl.xz (scripts/build_panel.py). Steps:
1. Validation (2024): fit on years before it, compare price signals alone with price signals
   plus filing catalysts (insider trades, order wins), and choose the paper-trading exit rule.
2. Test (from --split): fit the chosen recipe on years before it, judge it on the rest, and
   paper-trade the test stretch with the chosen rule.
3. Refit on all years for daily use: config/gem_model.pkl.
Writes data/gems/eval.json and data/gems/paper_backtest.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from eqr.gems.catalysts import CATALYST_FEATURES, IncompleteFetch
from eqr.gems.catalysts import load as load_events
from eqr.gems.catalysts import update as update_events
from eqr.gems.features import FEATURES, build, daily, signals
from eqr.gems.model import GAIN_BAR, GemModel, evaluate, fit
from eqr.gems.panel import load
from eqr.gems.paper import choose_rules, simulate, summary

ROOT = Path(__file__).resolve().parent.parent
EMBARGO = timedelta(days=100)  # training outcomes must end before the judged stretch starts


def pct(x: float) -> str:
    return f"{x:+.1%}"


def show(label: str, result: dict) -> None:
    p, e = result["picks"], result["everything"]
    print(
        f"  {label}: top 20 hit {p['hit_rate']:.0%}, crashed {p['crash_rate']:.0%}, "
        f"after tax avg {pct(p['mean_after_tax'])} median {pct(p['median_after_tax'])} "
        f"(all stocks: hit {e['hit_rate']:.0%}, avg {pct(e['mean_after_tax'])})"
    )


def scored(model: GemModel, rows: pd.DataFrame) -> pd.DataFrame:
    out = rows.copy()
    out[["p_gain", "p_crash"]] = model.score(out)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="2025-01-01")
    ap.add_argument("--valid", default="2024-01-01")
    ap.add_argument("--no-fetch", action="store_true", help="use saved filing events only")
    args = ap.parse_args()
    split, valid = date.fromisoformat(args.split), date.fromisoformat(args.valid)
    t0 = time.time()
    gems = ROOT / "data" / "gems"
    panel = load(gems / "panel.pkl.xz")
    factors = {
        (k, date.fromisoformat(d)): f
        for k, d, f in json.loads((gems / "nse_factors.json").read_text())
    }
    events_path = gems / "events.pkl.xz"
    try:
        if args.no_fetch:
            events, covered = load_events(events_path)
        else:
            from eqr.pipeline import Context

            client = Context().client
            for attempt in range(3):  # read windows are cached, so a retry asks only for gaps
                try:
                    events, covered = update_events(events_path, client, date.today())
                    break
                except IncompleteFetch as exc:
                    print(f"Filing read incomplete (attempt {attempt + 1}): {exc}")
                    if attempt == 2:
                        raise
                    time.sleep(120)
    except Exception as exc:  # noqa: BLE001 - the price model still fits without filings
        print(f"Filing events unavailable, fitting on prices only: {exc}")
        events, covered = load_events(events_path)
    if events is not None:
        print(f"{len(events):,} filing events, {covered[0]} to {covered[1]}")

    full = signals(panel, factors)
    feats = build(panel, factors, events, covered, full=full)
    del panel
    print(
        f"{len(feats):,} stock-months from {feats['day'].min()} to {feats['day'].max()} ({time.time() - t0:.0f}s)"
    )
    recipes = {"prices": FEATURES}
    if events is not None:
        recipes["prices + filings"] = FEATURES + CATALYST_FEATURES

    # 1. Validation year
    v_train = feats[feats["day"] < valid - EMBARGO]
    v_test = feats[(feats["day"] >= valid) & (feats["day"] < split)]
    print(f"\nValidation {valid} to {split}:")
    v_results, v_models = {}, {}
    for name, cols in recipes.items():
        v_models[name] = fit(v_train, cols)
        v_results[name] = evaluate(v_models[name], v_test)
        show(name, v_results[name])
    chosen = max(v_results, key=lambda n: v_results[n]["picks"]["mean_after_tax"])
    print(f"  Chosen: {chosen}")

    px_cols = ["day", "key", "close", "lp", "volume", "r"]
    v_daily = scored(v_models[chosen], daily(full, valid, split, events, covered))
    v_px = full.loc[(full["day"] >= valid) & (full["day"] < split), px_cols]
    rules, rule_results = choose_rules(v_px, v_daily)
    print("  Paper portfolio (Rs 20 lakh, up to 5 positions) on the validation year:")
    for r in sorted(rule_results, key=lambda r: -r["growth_after_tax"]):
        print(
            f"    {r['rules']}: {r['trades']} trades, {r['growth_after_tax']:+.1%} after tax, "
            f"{r['quarters_met']} of {r['quarters_full']} quarters at +{GAIN_BAR:.0%}, "
            f"worst drop {r['max_drawdown']:.0%}"
        )
    print(f"  Chosen rule: {rules.describe()}")
    del v_daily, v_px

    # 2. Held-out test
    cols = recipes[chosen]
    model = fit(feats[feats["day"] < split - EMBARGO], cols)
    test = feats[feats["day"] >= split]
    result = evaluate(model, test)
    print(
        f"\nHeld-out test {split} on, {result['months']} months. Bar: +{GAIN_BAR:.1%} gross in a quarter = 20% after tax and costs."
    )
    show(chosen, result)
    print(
        f"  Months where the 20 picks together made 20%+ after tax: {result['months_picks_hit_20pct_after_tax']} of {len(result['pick_month_after_tax'])}"
    )
    t_daily = scored(model, daily(full, split, None, events, covered))
    t_px = full.loc[full["day"] >= split, px_cols]
    book = simulate(t_px, t_daily, rules)
    s = summary(book)
    print(
        f"  Paper portfolio on the test stretch: Rs {s['capital']:,.0f} -> Rs {s['equity']:,.0f} "
        f"({s['growth']:+.1%} before tax, Rs {s['after_tax_equity']:,.0f} after tax on realised gains); "
        f"{s['trades']} trades, {s['won']} made money; {s['quarters_met']} of {s['quarters_full']} "
        f"full quarters cleared +{GAIN_BAR:.1%}; worst drop {s['max_drawdown']:.0%}"
    )
    for q in s["quarters"]:
        print(f"    {q['quarter']}: {q['growth']:+.1%}{' (part)' if q['partial'] else ''}")
    (gems / "paper_backtest.json").write_text(
        json.dumps(
            {
                "kind": "backtest",
                "model_fitted_to": str(split - EMBARGO),
                "tested_from": str(split),
                "recipe": chosen,
                "rule_choice": rule_results,
                "book": book,
            },
            default=str,
        )
    )
    del t_daily, t_px

    # 3. Daily model on all years
    final = fit(feats, cols)
    final.meta.update(
        {
            "tested_on": f"{split} on",
            "test": result,
            "recipe": chosen,
            "validation": {
                n: {k: r[k] for k in ("picks", "everything")} for n, r in v_results.items()
            },
            "paper_rules": asdict(rules),
            "catalysts_from": str(covered[0]) if covered else None,
        }
    )
    final.save(ROOT / "config" / "gem_model.pkl")
    (gems / "eval.json").write_text(json.dumps(result, indent=2, default=str))
    print(f"\nSaved config/gem_model.pkl ({(time.time() - t0) / 60:.1f} min)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
