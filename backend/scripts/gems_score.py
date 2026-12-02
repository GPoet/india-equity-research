"""Score today's gems for the site and run the agent's paper-trading book.

Needs data/gems (price history, from the gems-model workflow's cache) and config/gem_model.pkl.
Writes data/gems/latest.json (today's gems), data/gems/ledger.json (the live paper book, its
raw state) and data/gems/paper.json (the book and the held-out backtest, as the site shows them).

Usage: uv run python scripts/gems_score.py
Set GROK_READS_PER_DAY to read X chatter for the top gems with the signed-in `grok` CLI.
Skips cleanly (exit 0) when the price history or model is missing.
"""

from __future__ import annotations

import json
import logging
import sys
import time
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd

from eqr.app.scanner import safe_key
from eqr.app.serialize import clean
from eqr.gems import chatter
from eqr.gems.catalysts import load as load_events
from eqr.gems.catalysts import recent
from eqr.gems.catalysts import update as update_events
from eqr.gems.daily import earnings, extend, score, scored
from eqr.gems.features import daily, signals
from eqr.gems.model import GemModel
from eqr.gems.panel import load, nse_factors, save
from eqr.gems.paper import CANDIDATES, MIN_TURNOVER, Rules, new_book, step, view
from eqr.listings import all_names
from eqr.pipeline import Context
from eqr.sources.bse import BseSource, bse_client

ROOT = Path(__file__).resolve().parent.parent
GEMS = ROOT / "data" / "gems"


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text()) if path.exists() else default
    except (OSError, ValueError):
        return default


def load_names(ctx: Context) -> dict[str, dict[str, Any]]:
    nse_names, _ = all_names(ctx.client)
    names: dict[str, dict[str, Any]] = {k: {"name": v, "ticker": k} for k, v in nse_names.items()}
    try:
        for code, info in BseSource(bse_client(ctx.cache), ctx.cache).scrips().items():
            names[f"BSE:{code}"] = {
                "name": info["name"],
                "ticker": info["ticker"],
                "link": info["url"] or None,
            }
    except Exception as exc:  # noqa: BLE001 - names are labels only
        print(f"BSE names unavailable: {exc}")
    return names


def load_scan_rows() -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    for f in ("latest.json", "current.json"):
        for r in read_json(ROOT / "data" / "scan" / f, {}).get("rows", []):
            rows.setdefault(r.get("key", r["symbol"]), r)
    return rows


def company_financials(key: str) -> dict[str, Any] | None:
    d = read_json(ROOT / "data" / "scan" / "companies" / f"{safe_key(key)}.json", {})
    return d.get("financials")


def run_book(
    book: dict[str, Any],
    full: pd.DataFrame,
    rows: pd.DataFrame,
    model: GemModel,
    red: set[str],
) -> dict[str, Any]:
    """Advance the live paper book through every trading day it has not seen. A new book starts
    on the latest day (its first calls fill on the next trading day)."""
    days = sorted(
        d
        for d in rows["day"].unique()
        if book["last_day"] is None or d.isoformat() > book["last_day"]
    )
    if book["last_day"] is None:
        days = days[-1:]
    for d in days:
        px = full[(full["day"] == d) & (full["volume"] > 0)]
        prices = dict(
            zip(
                px["key"].astype(str),
                zip(px["close"].astype(float), px["lp"].astype(float), strict=True),
                strict=True,
            )
        )
        today = scored(model, rows[rows["day"] == d])
        ok = today[(today["avg_turnover"] >= MIN_TURNOVER) & ~today["key"].astype(str).isin(red)]
        calls = [
            {
                "key": str(r.key),
                "p_gain": r.p_gain,
                "p_crash": r.p_crash,
                "turnover": r.avg_turnover,
            }
            for r in ok.sort_values("rank", ascending=False).head(CANDIDATES).itertuples()
        ]
        book = step(book, d, prices, calls)
    return book


def main() -> int:
    logging.basicConfig(level=logging.WARNING)
    model = GemModel.load(ROOT / "config" / "gem_model.pkl")
    if model is None or not (GEMS / "panel.pkl.xz").exists():
        print("Gem model or price history not available yet; skipping")
        return 0
    t0 = time.time()
    ctx = Context()
    bse = bse_client(ctx.cache)
    panel = load(GEMS / "panel.pkl.xz")
    last_before = max(panel["day"])
    panel = extend(panel, ctx.client, bse, ctx.cache, date.today())
    factors_path = GEMS / "nse_factors.json"
    factors = {(k, date.fromisoformat(d)): f for k, d, f in read_json(factors_path, [])}
    if max(panel["day"]) > last_before:
        factors.update(nse_factors(ctx.client, last_before, date.today()))
        factors_path.write_text(
            json.dumps([[k, d.isoformat(), f] for (k, d), f in factors.items()])
        )
        save(panel, GEMS / "panel.pkl.xz")
    try:
        events, covered = update_events(GEMS / "events.pkl.xz", ctx.client, date.today())
    except Exception as exc:  # noqa: BLE001 - gems still score on prices alone
        print(f"Filing events not refreshed: {exc}")
        events, covered = load_events(GEMS / "events.pkl.xz")

    full = signals(panel, factors)
    del panel
    as_of = max(full["day"])
    book = read_json(GEMS / "ledger.json", None)
    since = (
        min(as_of, date.fromisoformat(book["last_day"])) if book and book.get("last_day") else as_of
    )
    rows = daily(full, since, None, events, covered)

    names = load_names(ctx)
    scan_rows = load_scan_rows()
    today = rows[rows["day"] == as_of]
    top = scored(model, today).sort_values("rank", ascending=False).head(100)
    extras: dict[str, dict[str, Any]] = {}
    for key in top["key"].astype(str):
        symbol = key.removeprefix("BSE:")
        extras[key] = {
            "catalysts": recent(events, symbol, as_of)
            if events is not None and not key.startswith("BSE:")
            else None,
            "earnings": earnings(company_financials(key)),
        }

    store = read_json(GEMS / "chatter.json", {})
    budget = chatter.per_day_budget()
    if budget:
        queue = [
            {
                "key": str(r.key),
                "name": names.get(str(r.key), {}).get("name", str(r.key)),
                "ticker": names.get(str(r.key), {}).get("ticker", str(r.key).removeprefix("BSE:")),
                "exchange": str(r.exchange),
                "series": str(r.series),
            }
            for r in top.head(15).itertuples()
            if not scan_rows.get(str(r.key), {}).get("red_flags")
        ]
        store = chatter.refresh(store, queue, budget, date.today())
        (GEMS / "chatter.json").write_text(json.dumps(store))
    for key, read in store.get("reads", {}).items():
        if key in extras:
            extras[key]["chatter"] = read

    gem_rows = score(today, model, names, scan_rows, extras)
    test = model.meta.get("test", {})
    out = {
        "as_of": as_of,
        "gain_bar": model.meta.get("gain_bar"),
        "crash_bar": model.meta.get("crash_bar"),
        "tested_on": model.meta.get("tested_on"),
        "recipe": model.meta.get("recipe", "prices"),
        "validation": model.meta.get("validation"),
        "catalysts_from": model.meta.get("catalysts_from"),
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
        "chatter_limit_hit": store.get("limit_hit"),
        "rows": gem_rows,
    }
    (GEMS / "latest.json").write_text(json.dumps(clean(out)))

    red = {k for k, r in scan_rows.items() if r.get("red_flags")}
    rules = (
        Rules(**model.meta["paper_rules"])
        if model.meta.get("paper_rules")
        else Rules("target, stop, quarter")
    )
    book = book or new_book(rules)
    if not book["closed"] and book["rules"] != asdict(rules):
        # Nothing has been sold yet: switch to the rule the latest validation chose. After the
        # first sale the book keeps its rule, so its record stays one strategy.
        book = {**book, "rules": asdict(rules)}
    book = run_book(book, full, rows, model, red)
    (GEMS / "ledger.json").write_text(json.dumps(book, default=str))
    backtest = read_json(GEMS / "paper_backtest.json", None)
    paper = {
        "live": view(book, names),
        "backtest": (
            {
                **{k: v for k, v in backtest.items() if k != "book"},
                **view(backtest["book"], names),
            }
            if backtest
            else None
        ),
    }
    (GEMS / "paper.json").write_text(json.dumps(clean(paper), default=str))
    print(
        f"Scored {len(gem_rows)} gems for {as_of}; paper book: {len(book['open'])} open, "
        f"{len(book['pending_buy'])} buy calls, {len(book['closed'])} closed ({time.time() - t0:.0f}s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
