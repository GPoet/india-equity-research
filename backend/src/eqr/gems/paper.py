"""Paper trading on the gem agent's calls: it buys the top gems, sells on a written exit rule,
and records every trade with dates, prices, costs, tax and profit after tax.

The same step runs in two places, so they cannot drift:
- a backtest over days the model never saw (fitted on earlier years), and
- the live book, advanced one trading day at a time by the daily job.

Fills are honest about timing: a call made on a day's close is filled at the next trading
day's close (the call is only known after the market shuts). A stock that does not trade on
the fill day is not bought; a sale waits until the stock trades."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

import numpy as np
import pandas as pd

from eqr.gems.model import COSTS, CRASH_BAR, GAIN_BAR, TAX

POSITION = 100_000.0  # rupees per trade in the stored book (the site rescales to any amount)
CAPACITY_SHARE = 0.05  # an order above ~5% of a day's value traded moves the price
MIN_TURNOVER = POSITION / CAPACITY_SHARE  # Rs 20 lakh a day, so a Rs 1 lakh order can fill
CANDIDATES = 30  # ranked calls looked at each day


@dataclass(frozen=True)
class Rules:
    name: str
    picks_per_day: int = 2
    max_open: int = 10
    target: float | None = GAIN_BAR  # sell when up this much (gross) ...
    trail: float | None = None  # ... or, once there, on this fall from the peak
    stop: float | None = CRASH_BAR  # sell when down this much
    max_days: int = 63  # sell after a quarter of trading days whatever happens

    def describe(self) -> str:
        parts = []
        if self.target is not None and self.trail is None:
            parts.append(f"sell at +{self.target:.1%}")
        if self.target is not None and self.trail is not None:
            parts.append(
                f"after reaching +{self.target:.1%}, sell on a {self.trail:.0%} fall from the peak"
            )
        if self.stop is not None:
            parts.append(f"cut at {self.stop:.0%}")
        parts.append(f"sell after {self.max_days} trading days")
        return (
            f"Buy the top {self.picks_per_day} new calls a day, up to {self.max_open} open; "
            + ", ".join(parts)
            + "."
        )


CANDIDATE_RULES = (
    Rules("target, stop, quarter"),
    Rules("trail after target", trail=0.10),
    Rules("stop and quarter", target=None),
    Rules("hold a quarter", target=None, stop=None),
    Rules("target, stop, quarter (1 a day)", picks_per_day=1),
    Rules("trail after target (1 a day)", picks_per_day=1, trail=0.10),
)


def new_book(rules: Rules) -> dict[str, Any]:
    return {
        "rules": asdict(rules),
        "started": None,
        "last_day": None,
        "open": [],
        "pending_buy": [],
        "pending_sell": [],
        "closed": [],
        "missed": 0,
    }


def rules_of(book: dict[str, Any]) -> Rules:
    return Rules(**book["rules"])


def _exit_reason(pos: dict[str, Any], lp: float, rules: Rules) -> str | None:
    gain = float(np.exp(lp - pos["lp"]) - 1)
    peak = float(np.exp(pos["peak_lp"] - pos["lp"]) - 1)
    if rules.stop is not None and gain <= rules.stop:
        return "stop loss"
    if rules.target is not None:
        if rules.trail is None and gain >= rules.target:
            return "target reached"
        if rules.trail is not None and peak >= rules.target:
            if np.exp(lp - pos["peak_lp"]) - 1 <= -rules.trail:
                return "fell back from the peak"
    if pos["held"] >= rules.max_days:
        return "a quarter is up"
    return None


def step(
    book: dict[str, Any],
    day: date,
    prices: dict[str, tuple[float, float]],
    candidates: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Advance the book by one trading day. `prices`: key -> (close, split-adjusted log price)
    for stocks that traded that day. `candidates`: that day's calls, best first, each with
    key, p_gain, p_crash, turnover. Returns a new book."""
    rules = rules_of(book)
    iso = day.isoformat()
    closed = list(book["closed"])
    still_selling = []
    sold = set()
    for ps in book["pending_sell"]:
        pos = next(p for p in book["open"] if p["key"] == ps["key"])
        if ps["key"] in prices:
            close, lp = prices[ps["key"]]
            closed.append(
                {
                    "key": pos["key"],
                    "buy_signal": pos["signal_day"],
                    "buy_day": pos["day"],
                    "buy_price": pos["price"],
                    "sell_signal": ps["signal_day"],
                    "sell_day": iso,
                    "sell_price": close,
                    "reason": ps["reason"],
                    "held": pos["held"] + 1,
                    "gross": float(np.exp(lp - pos["lp"]) - 1),
                    "p_gain": pos["p_gain"],
                    "p_crash": pos["p_crash"],
                    "turnover": pos["turnover"],
                }
            )
            sold.add(ps["key"])
        else:
            still_selling.append(ps)

    held_open = []
    for p in book["open"]:
        if p["key"] in sold:
            continue
        q = dict(p, held=p["held"] + 1)
        if q["key"] in prices:
            close, lp = prices[q["key"]]
            q["last_price"], q["last_lp"], q["last_day"] = close, lp, iso
            q["peak_lp"] = max(q["peak_lp"], lp)
        held_open.append(q)

    missed = book["missed"]
    for pb in book["pending_buy"]:
        if pb["key"] in prices and all(p["key"] != pb["key"] for p in held_open):
            close, lp = prices[pb["key"]]
            held_open.append(
                {
                    **pb,
                    "day": iso,
                    "price": close,
                    "lp": lp,
                    "peak_lp": lp,
                    "held": 0,
                    "last_price": close,
                    "last_lp": lp,
                    "last_day": iso,
                }
            )
        else:
            missed += 1

    selling = {ps["key"] for ps in still_selling}
    new_sells = list(still_selling)
    for q in held_open:
        if q["key"] in selling or q["key"] not in prices or q["day"] == iso:
            continue
        reason = _exit_reason(q, prices[q["key"]][1], rules)
        if reason:
            new_sells.append({"key": q["key"], "signal_day": iso, "reason": reason})

    taken = {q["key"] for q in held_open}
    slots = min(rules.picks_per_day, rules.max_open - len(held_open))
    buys = []
    for c in candidates:
        if len(buys) >= slots:
            break
        if c["key"] in taken:
            continue
        buys.append(
            {
                "key": c["key"],
                "signal_day": iso,
                "p_gain": float(c["p_gain"]),
                "p_crash": float(c["p_crash"]),
                "turnover": float(c["turnover"]),
            }
        )
        taken.add(c["key"])
    return {
        **book,
        "started": book["started"] or iso,
        "last_day": iso,
        "open": held_open,
        "pending_buy": buys,
        "pending_sell": new_sells,
        "closed": closed,
        "missed": missed,
    }


def money(gross: float, size: float = POSITION) -> dict[str, float]:
    """One trade in rupees: costs on the round trip, short-term capital gains tax on a profit
    (20% + 4% cess), profit after tax. Losses pay no tax here; the summary sets them off."""
    pnl = size * gross
    costs = size * COSTS
    net = pnl - costs
    tax = TAX * max(net, 0.0)
    return {"pnl": pnl, "costs": costs, "tax": tax, "pat": net - tax}


def _fy(iso: str) -> str:
    d = date.fromisoformat(iso)
    start = d.year if d.month >= 4 else d.year - 1
    return f"FY{(start + 1) % 100:02d}"


def summary(closed: list[dict[str, Any]], rules: Rules, size: float = POSITION) -> dict[str, Any]:
    """Totals for closed trades. Tax is worked out per financial year with losses set off
    against gains, as the Income Tax Act allows for short-term capital losses."""
    if not closed:
        return {"trades": 0}
    nets: dict[str, float] = {}
    gross_pnl = costs = 0.0
    for t in closed:
        m = money(t["gross"], size)
        gross_pnl += m["pnl"]
        costs += m["costs"]
        fy = _fy(t["sell_day"])
        nets[fy] = nets.get(fy, 0.0) + m["pnl"] - m["costs"]
    tax = sum(TAX * max(v, 0.0) for v in nets.values())
    pat = gross_pnl - costs - tax
    g = np.array([t["gross"] for t in closed])
    capital = rules.max_open * size
    first = min(t["buy_day"] for t in closed)
    last = max(t["sell_day"] for t in closed)
    return {
        "trades": len(closed),
        "won": int((g - COSTS > 0).sum()),
        "reached_target": int((g >= GAIN_BAR).sum()),
        "crashed": int((g <= CRASH_BAR).sum()),
        "avg_gross": float(g.mean()),
        "median_gross": float(np.median(g)),
        "avg_held": float(np.mean([t["held"] for t in closed])),
        "gross_pnl": gross_pnl,
        "costs": costs,
        "tax": tax,
        "pat": pat,
        "capital": capital,
        "return_on_capital": pat / capital,
        "from": first,
        "to": last,
        "tax_by_fy": {k: TAX * max(v, 0.0) for k, v in sorted(nets.items())},
    }


def day_inputs(
    prices: pd.DataFrame, scored: pd.DataFrame
) -> Iterable[tuple[date, dict[str, tuple[float, float]], list[dict[str, Any]]]]:
    """(day, prices that day, that day's calls best first). `prices`: signals() rows (day, key,
    close, lp, volume). `scored`: eligible rows with p_gain and p_crash."""
    traded = prices[prices["volume"] > 0]
    by_day_px = {
        d: dict(
            zip(
                g["key"].astype(str),
                zip(g["close"].astype(float), g["lp"].astype(float), strict=True),
                strict=True,
            )
        )
        for d, g in traded.groupby("day", sort=True)
    }
    ok = scored[scored["avg_turnover"] >= MIN_TURNOVER]
    by_day_calls = {
        d: [
            {
                "key": str(r.key),
                "p_gain": r.p_gain,
                "p_crash": r.p_crash,
                "turnover": r.avg_turnover,
            }
            for r in g.sort_values("p_gain", ascending=False).head(CANDIDATES).itertuples()
        ]
        for d, g in ok.groupby("day", sort=True)
    }
    for d in sorted(by_day_px):
        yield d, by_day_px[d], by_day_calls.get(d, [])


def simulate(prices: pd.DataFrame, scored: pd.DataFrame, rules: Rules) -> dict[str, Any]:
    return replay(list(day_inputs(prices, scored)), rules)


def replay(
    inputs: list[tuple[date, dict[str, tuple[float, float]], list[dict[str, Any]]]],
    rules: Rules,
) -> dict[str, Any]:
    book = new_book(rules)
    for d, px, calls in inputs:
        book = step(book, d, px, calls)
    return book


def choose_rules(prices: pd.DataFrame, scored: pd.DataFrame) -> tuple[Rules, list[dict[str, Any]]]:
    """Pick the exit rule with the best after-tax return on capital over a validation stretch."""
    results = []
    inputs = list(day_inputs(prices, scored))
    for rules in CANDIDATE_RULES:
        book = replay(inputs, rules)
        s = summary(book["closed"], rules)
        results.append(
            {
                "rules": rules.name,
                **{
                    k: s.get(k)
                    for k in ("trades", "pat", "return_on_capital", "reached_target", "crashed")
                },
            }
        )
    best = max(results, key=lambda r: r["return_on_capital"] or -1e9)
    return next(r for r in CANDIDATE_RULES if r.name == best["rules"]), results


def view(
    book: dict[str, Any], names: dict[str, dict[str, Any]], size: float = POSITION
) -> dict[str, Any]:
    """The book as the site shows it: names, rupee figures per trade, open positions marked to
    the last close, pending calls, and the totals."""
    rules = rules_of(book)

    def label(key: str) -> dict[str, Any]:
        info = names.get(key, {})
        return {
            "key": key,
            "ticker": info.get("ticker", key.removeprefix("BSE:")),
            "name": info.get("name", key),
            "link": info.get("link"),
        }

    closed = [
        {**label(t["key"]), **t, **money(t["gross"], size)}
        for t in sorted(book["closed"], key=lambda t: t["sell_day"], reverse=True)
    ]
    selling = {ps["key"]: ps for ps in book["pending_sell"]}
    open_ = []
    for p in book["open"]:
        gross = float(np.exp(p["last_lp"] - p["lp"]) - 1)
        ps = selling.get(p["key"])
        open_.append(
            {
                **label(p["key"]),
                "buy_signal": p["signal_day"],
                "buy_day": p["day"],
                "buy_price": p["price"],
                "last_price": p["last_price"],
                "last_day": p["last_day"],
                "held": p["held"],
                "gross": gross,
                "p_gain": p["p_gain"],
                "p_crash": p["p_crash"],
                "turnover": p["turnover"],
                "sell_call": ps["reason"] if ps else None,
                "sell_signal": ps["signal_day"] if ps else None,
                **money(gross, size),
            }
        )
    return {
        "rules": asdict(rules),
        "rules_text": rules.describe(),
        "position": size,
        "started": book["started"],
        "last_day": book["last_day"],
        "open": sorted(open_, key=lambda p: p["buy_day"], reverse=True),
        "buy_calls": [{**label(b["key"]), **b} for b in book["pending_buy"]],
        "closed": closed,
        "missed": book["missed"],
        "summary": summary(book["closed"], rules, size),
    }
