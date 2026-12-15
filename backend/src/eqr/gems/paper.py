"""Paper trading on the gem agent's calls, run as a portfolio: a fixed budget (Rs 20 lakh), at
most a handful of positions, new money only into calls that clear a conviction bar, position
sizes chosen by the agent (bigger for stronger calls, never more than the stock's trading can
absorb), and profits compounding into later bets. Every trade is logged with dates, prices,
size, costs, tax and profit after tax, and every quarter's growth is measured against the bar
a quarter must clear (+26.8% gross = 20% after tax and costs).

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

CAPITAL = 2_000_000.0  # the agent's whole budget
CAPACITY_SHARE = 0.05  # an order above ~5% of a day's value traded moves the price
MIN_TICKET = 50_000.0  # smaller positions are not worth the attention
MIN_TURNOVER = MIN_TICKET / CAPACITY_SHARE  # Rs 10 lakh a day: below this nothing fills cleanly
CANDIDATES = 30  # ranked calls looked at each day

# A day's prices for one stock: close, split-adjusted log price, shares traded, day's move.
Price = tuple[float, float, float, float]


@dataclass(frozen=True)
class Rules:
    name: str
    max_open: int = 5
    min_odds: float = 0.45  # only calls at least this likely to clear the bar get money
    sizing: str = "conviction"  # "equal": budget / max_open; "conviction": more for stronger calls
    max_weight: float = 0.35  # no position above this share of the portfolio
    buys_per_day: int = 1
    build_days: int = 5  # sessions to build a position toward its chosen size
    target: float | None = GAIN_BAR  # sell when up this much (gross) ...
    trail: float | None = None  # ... or, once there, on this fall from the peak
    stop: float | None = CRASH_BAR  # sell when down this much
    max_days: int = 63  # sell after a quarter of trading days whatever happens

    def weight(self, p_gain: float) -> float:
        base = 1 / self.max_open
        if self.sizing == "equal":
            return base
        return min(self.max_weight, base * p_gain / self.min_odds)

    def describe(self) -> str:
        sizing = (
            "equal slices of the portfolio"
            if self.sizing == "equal"
            else f"{1 / self.max_open:.0%} of the portfolio, more for stronger calls (up to {self.max_weight:.0%})"
        )
        exits = []
        if self.target is not None and self.trail is None:
            exits.append(f"sell at +{self.target:.1%}")
        if self.target is not None and self.trail is not None:
            exits.append(
                f"after reaching +{self.target:.1%}, sell on a {self.trail:.0%} fall from the peak"
            )
        if self.stop is not None:
            exits.append(f"cut at {self.stop:.0%}")
        exits.append(f"sell after {self.max_days} trading days")
        return (
            f"At most {self.max_open} positions. Buys only calls with odds of {self.min_odds:.0%} or "
            f"better of clearing the bar, at most {self.buys_per_day} new a day, sized at {sizing}. "
            f"Each position is bought over up to {self.build_days} sessions and sold over as many as "
            "it takes, never more than 5% of a day's trading in the stock. Exits: "
            + ", ".join(exits)
            + "."
        )


def _grid() -> tuple[Rules, ...]:
    exits: dict[str, dict[str, Any]] = {
        "target, stop, quarter": {},
        "trail after target": {"trail": 0.10},
        "hold a quarter": {"target": None, "stop": None},
    }
    out = []
    for odds in (0.35, 0.45, 0.55):
        for sizing in ("equal", "conviction"):
            for ex_name, ex in exits.items():
                out.append(
                    Rules(
                        f"odds {odds:.0%}, {sizing}, {ex_name}", min_odds=odds, sizing=sizing, **ex
                    )
                )
    return tuple(out)


CANDIDATE_RULES = _grid()


def new_book(rules: Rules, capital: float = CAPITAL) -> dict[str, Any]:
    return {
        "kind": "portfolio",
        "rules": asdict(rules),
        "capital": capital,
        "cash": capital,
        "started": None,
        "last_day": None,
        "open": [],
        "pending_buy": [],
        "pending_sell": [],
        "closed": [],
        "missed": 0,
        "curve": [],
    }


def rules_of(book: dict[str, Any]) -> Rules:
    return Rules(**book["rules"])


def _value(pos: dict[str, Any]) -> float:
    """What the shares still held are worth at the last close."""
    return pos["units"] * float(np.exp(pos["last_lp"]))


def equity(book: dict[str, Any]) -> float:
    return book["cash"] + sum(_value(p) for p in book["open"])


def _gain(pos: dict[str, Any]) -> float:
    """Gain on the average buy price (split-adjusted), before costs."""
    return float(np.exp(pos["last_lp"] - pos["lp"]) - 1)


def _exit_reason(pos: dict[str, Any], rules: Rules) -> str | None:
    gain = _gain(pos)
    peak = float(np.exp(pos["peak_lp"] - pos["lp"]) - 1)
    if rules.stop is not None and gain <= rules.stop:
        return "stop loss"
    if rules.target is not None:
        if rules.trail is None and gain >= rules.target:
            return "target reached"
        if rules.trail is not None and peak >= rules.target:
            if np.exp(pos["last_lp"] - pos["peak_lp"]) - 1 <= -rules.trail:
                return "fell back from the peak"
    if pos["held"] >= rules.max_days:
        return "a quarter is up"
    return None


def _close_trade(pos: dict[str, Any], iso: str) -> dict[str, Any]:
    pnl = pos["sold_value"] - pos["cost"]
    return {
        "key": pos["key"],
        "buy_signal": pos["signal_day"],
        "buy_day": pos["day"],
        "buy_price": pos["cost"] / pos["shares"],
        "sell_signal": pos["selling"]["signal_day"],
        "sell_day": iso,
        "sell_price": pos["sold_value"] / pos["sold_shares"],
        "reason": pos["selling"]["reason"],
        "held": pos["held"],
        "gross": pos["sold_value"] / pos["cost"] - 1,
        "size": pos["cost"],
        "pnl": pnl,
        "costs": pos["costs"],
        "buy_sessions": pos["buy_sessions"],
        "sell_sessions": pos["sell_sessions"],
        "volume": pos["volume_in"],
        "p_gain": pos["p_gain"],
        "p_crash": pos["p_crash"],
        "turnover": pos["turnover"],
    }


def step(
    book: dict[str, Any],
    day: date,
    prices: dict[str, Price],
    candidates: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Advance the book by one trading day. `prices`: key -> (close, split-adjusted log price,
    shares traded, day's move) for stocks that traded. `candidates`: that day's calls, best
    first, each with key, p_gain, p_crash, turnover. Returns a new book.

    Buying and selling are spread over days: on any day the book trades at most 5% of the
    value the stock traded that day, at the close. A position is built over up to
    `build_days` sessions toward the size the agent chose; a sale continues until all is sold."""
    rules = rules_of(book)
    iso = day.isoformat()
    cash = float(book["cash"])
    closed = list(book["closed"])
    missed = book["missed"]

    # Mark every position to today's close.
    positions = []
    for p in book["open"]:
        q = dict(p, held=p["held"] + 1)
        if q["key"] in prices:
            close, lp, volume, change = prices[q["key"]]
            q.update(last_price=close, last_lp=lp, last_day=iso, volume=volume, change=change)
            if q["units"] > 0:
                q["peak_lp"] = max(q["peak_lp"], lp)
        else:
            q.update(volume=0.0, change=0.0)
        positions.append(q)

    # Yesterday's buy calls open new positions (bought from today, up to the chosen size).
    worth = cash + sum(_value(p) for p in positions)
    for pb in book["pending_buy"]:
        if any(p["key"] == pb["key"] for p in positions) or len(positions) >= rules.max_open:
            missed += 1
            continue
        target = min(rules.weight(pb["p_gain"]) * worth, cash)
        if target < MIN_TICKET:
            missed += 1
            continue
        positions.append(
            {
                **pb,
                "day": None,
                "target": target,
                "cost": 0.0,
                "units": 0.0,
                "shares": 0.0,
                "costs": 0.0,
                "lp": 0.0,
                "peak_lp": -np.inf,
                "held": 0,
                "building": True,
                "buy_sessions": 0,
                "build_days_used": 0,
                "selling": None,
                "sold_value": 0.0,
                "sold_shares": 0.0,
                "sell_sessions": 0,
                "volume_in": None,
                "last_price": None,
                "last_lp": 0.0,
                "last_day": None,
                "volume": None,
                "change": None,
            }
        )

    kept = []
    for q in positions:
        px = prices.get(q["key"])
        room = CAPACITY_SHARE * px[0] * px[2] if px else 0.0  # 5% of today's value traded
        if q["selling"] and px and q["units"] > 0:
            close, lp = px[0], px[1]
            value = q["units"] * float(np.exp(lp))
            sell = value if value - room < max(5_000.0, 0.01 * q["cost"]) else room
            q["units"] -= sell / float(np.exp(lp))
            q["sold_value"] += sell
            q["sold_shares"] += sell / close
            q["costs"] += sell * COSTS / 2
            q["sell_sessions"] += 1
            cash += sell * (1 - COSTS / 2)
            if sell >= value:
                closed.append(_close_trade(q, iso))
                continue
        elif q["building"]:
            q["build_days_used"] += 1
            buy = min(q["target"] - q["cost"], room, cash / (1 + COSTS / 2))
            if px and buy >= 1_000.0:
                close, lp, volume = px[0], px[1], px[2]
                q["units"] += buy / float(np.exp(lp))
                q["shares"] += buy / close
                q["cost"] += buy
                q["costs"] += buy * COSTS / 2
                q["buy_sessions"] += 1
                q["lp"] = float(np.log(q["cost"] / q["units"]))
                q["peak_lp"] = max(q["peak_lp"], lp)
                q.update(last_price=close, last_lp=lp, last_day=iso)
                if q["day"] is None:
                    q.update(day=iso, held=0, volume_in=volume)
                cash -= buy * (1 + COSTS / 2)
            if q["cost"] >= 0.99 * q["target"] or q["build_days_used"] >= rules.build_days:
                q["building"] = False
            if not q["building"] and q["cost"] == 0:
                missed += 1  # never traded while the agent was buying
                continue
        kept.append(q)

    # Sell calls at today's close (carried out from the next session).
    for q in kept:
        if q["selling"] or q["units"] <= 0 or q["last_day"] != iso or q["day"] == iso:
            continue
        reason = _exit_reason(q, rules)
        if reason:
            q["selling"] = {"reason": reason, "signal_day": iso}
            q["building"] = False

    # Buy calls for tomorrow: only when there is a free slot and money, only strong calls.
    taken = {q["key"] for q in kept}
    slots = min(rules.buys_per_day, rules.max_open - len(kept))
    buys: list[dict[str, Any]] = []
    if cash >= MIN_TICKET:
        for c in candidates:
            if len(buys) >= slots or c["p_gain"] < rules.min_odds:
                break  # best first: nothing further down clears the bar either
            if c["key"] in taken:
                continue
            px = prices.get(c["key"])
            buys.append(
                {
                    "key": c["key"],
                    "signal_day": iso,
                    "p_gain": float(c["p_gain"]),
                    "p_crash": float(c["p_crash"]),
                    "turnover": float(c["turnover"]),
                    "signal_price": px[0] if px else None,
                    "signal_volume": px[2] if px else None,
                    "signal_change": px[3] if px else None,
                }
            )
            taken.add(c["key"])
    out = {
        **book,
        "cash": cash,
        "started": book["started"] or iso,
        "last_day": iso,
        "open": kept,
        "pending_buy": buys,
        "pending_sell": [],
        "closed": closed,
        "missed": missed,
    }
    out["curve"] = [*book["curve"], [iso, round(equity(out), 2)]]
    return out


def money(pnl: float, costs: float) -> dict[str, float]:
    """One trade in rupees: short-term capital gains tax on a profit after costs (20% + 4%
    cess) and profit after tax. Losses pay no tax here; the summary sets them off."""
    net = pnl - costs
    tax = TAX * max(net, 0.0)
    return {"pnl": pnl, "costs": costs, "tax": tax, "pat": net - tax}


def _fy(iso: str) -> str:
    d = date.fromisoformat(iso)
    start = d.year if d.month >= 4 else d.year - 1
    return f"FY{(start + 1) % 100:02d}"


def quarters(curve: list[list[Any]], capital: float) -> list[dict[str, Any]]:
    """Growth of the whole portfolio (marked to market, before tax) in each calendar quarter,
    against the bar a quarter must clear."""
    if not curve:
        return []
    s = pd.Series({pd.Timestamp(d): v for d, v in curve}).sort_index()
    out, prev = [], capital
    for q, v in s.groupby(s.index.to_period("Q")):
        end = float(v.iloc[-1])
        growth = end / prev - 1
        out.append(
            {
                "quarter": f"{q.year} Q{q.quarter}",
                "from": v.index[0].date().isoformat(),
                "to": v.index[-1].date().isoformat(),
                "start": prev,
                "end": end,
                "growth": growth,
                "met": growth >= GAIN_BAR,
                "partial": len(v) < 55,  # under ~55 trading days: the quarter is not complete
            }
        )
        prev = end
    return out


def summary(book: dict[str, Any]) -> dict[str, Any]:
    """Portfolio totals. Tax is worked out per financial year on realised trades, with losses
    set off against gains, as the Income Tax Act allows for short-term capital losses."""
    closed = book["closed"]
    capital = book["capital"]
    now = equity(book) if book["last_day"] else capital
    nets: dict[str, float] = {}
    gross_pnl = costs = 0.0
    for t in closed:
        m = money(t["pnl"], t["costs"])
        gross_pnl += m["pnl"]
        costs += m["costs"]
        fy = _fy(t["sell_day"])
        nets[fy] = nets.get(fy, 0.0) + m["pnl"] - m["costs"]
    tax = sum(TAX * max(v, 0.0) for v in nets.values())
    curve = np.array([v for _, v in book["curve"]] or [capital], dtype="float64")
    peak = np.maximum.accumulate(curve)
    qs = quarters(book["curve"], capital)
    full = [q for q in qs if not q["partial"]]
    g = np.array([t["gross"] for t in closed], dtype="float64")
    return {
        "trades": len(closed),
        "won": int((g - COSTS > 0).sum()),
        "reached_target": int((g >= GAIN_BAR).sum()),
        "crashed": int((g <= CRASH_BAR).sum()),
        "avg_gross": float(g.mean()) if len(g) else None,
        "median_gross": float(np.median(g)) if len(g) else None,
        "avg_held": float(np.mean([t["held"] for t in closed])) if closed else None,
        "capital": capital,
        "equity": now,
        "cash": book["cash"],
        "invested": now - book["cash"],
        "growth": now / capital - 1,
        "gross_pnl": gross_pnl,
        "costs": costs,
        "tax": tax,
        "pat": gross_pnl - costs - tax,
        "after_tax_equity": now - tax,
        "max_drawdown": float((curve / peak - 1).min()),
        "quarters": qs,
        "quarters_met": sum(q["met"] for q in full),
        "quarters_full": len(full),
        "from": book["started"],
        "to": book["last_day"],
        "tax_by_fy": {k: TAX * max(v, 0.0) for k, v in sorted(nets.items())},
    }


def prices_of(rows: pd.DataFrame) -> dict[str, Price]:
    """One day's signals() rows (day, key, close, lp, volume, r) for stocks that traded."""
    traded = rows[rows["volume"] > 0]
    return dict(
        zip(
            traded["key"].astype(str),
            zip(
                traded["close"].astype(float),
                traded["lp"].astype(float),
                traded["volume"].astype(float),
                np.expm1(traded["r"].astype(float)),
                strict=True,
            ),
            strict=True,
        )
    )


def calls_of(scored: pd.DataFrame) -> list[dict[str, Any]]:
    """One day's scored rows as calls, best first (only stocks a minimum ticket can fill)."""
    ok = scored[scored["avg_turnover"] >= MIN_TURNOVER]
    return [
        {"key": str(r.key), "p_gain": r.p_gain, "p_crash": r.p_crash, "turnover": r.avg_turnover}
        for r in ok.sort_values("p_gain", ascending=False).head(CANDIDATES).itertuples()
    ]


def day_inputs(
    prices: pd.DataFrame, scored: pd.DataFrame
) -> Iterable[tuple[date, dict[str, Price], list[dict[str, Any]]]]:
    """(day, prices that day, that day's calls best first)."""
    by_day_px = {d: prices_of(g) for d, g in prices.groupby("day", sort=True)}
    by_day_calls = {d: calls_of(g) for d, g in scored.groupby("day", sort=True)}
    for d in sorted(by_day_px):
        yield d, by_day_px[d], by_day_calls.get(d, [])


def replay(
    inputs: list[tuple[date, dict[str, Price], list[dict[str, Any]]]], rules: Rules
) -> dict[str, Any]:
    book = new_book(rules)
    for d, px, calls in inputs:
        book = step(book, d, px, calls)
    return book


def simulate(prices: pd.DataFrame, scored: pd.DataFrame, rules: Rules) -> dict[str, Any]:
    return replay(list(day_inputs(prices, scored)), rules)


def choose_rules(prices: pd.DataFrame, scored: pd.DataFrame) -> tuple[Rules, list[dict[str, Any]]]:
    """Pick the odds bar, sizing and exit rule that grew the portfolio most over a validation
    stretch (after tax)."""
    inputs = list(day_inputs(prices, scored))
    results = []
    for rules in CANDIDATE_RULES:
        s = summary(replay(inputs, rules))
        results.append(
            {
                "rules": rules.name,
                "trades": s["trades"],
                "growth_after_tax": s["after_tax_equity"] / s["capital"] - 1,
                "quarters_met": s["quarters_met"],
                "quarters_full": s["quarters_full"],
                "max_drawdown": s["max_drawdown"],
            }
        )
    best = max(results, key=lambda r: r["growth_after_tax"])
    return next(r for r in CANDIDATE_RULES if r.name == best["rules"]), results


def view(book: dict[str, Any], names: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The book as the site shows it: names, rupee figures per trade, open positions marked to
    the last close, pending calls with their planned size, and the totals."""
    rules = rules_of(book)
    worth = equity(book)

    def label(key: str) -> dict[str, Any]:
        info = names.get(key, {})
        return {
            "key": key,
            "ticker": info.get("ticker", key.removeprefix("BSE:")),
            "name": info.get("name", key),
            "link": info.get("link"),
        }

    closed = [
        {**label(t["key"]), **t, **money(t["pnl"], t["costs"])}
        for t in sorted(book["closed"], key=lambda t: t["sell_day"], reverse=True)
    ]
    open_ = []
    for p in book["open"]:
        value = _value(p)
        sell_cost = value * COSTS / 2
        if p["selling"]:
            status = f"selling ({p['selling']['reason']}): {p['sell_sessions']} sessions so far"
        elif p["building"]:
            status = f"buying: {p['buy_sessions']} sessions, {p['cost'] / p['target']:.0%} of the size it chose"
        else:
            status = "holding"
        open_.append(
            {
                **label(p["key"]),
                "buy_signal": p["signal_day"],
                "buy_day": p["day"],
                "buy_price": p["cost"] / p["shares"] if p["shares"] else None,
                "last_price": p["last_price"],
                "last_day": p["last_day"],
                "held": p["held"] if p["day"] else 0,
                "gross": _gain(p) if p["units"] > 0 else None,
                "size": p["cost"],
                "target": p["target"],
                "value": value,
                "weight": value / worth if worth else None,
                "volume": p.get("volume"),
                "change": p.get("change"),
                "p_gain": p["p_gain"],
                "p_crash": p["p_crash"],
                "turnover": p["turnover"],
                "status": status,
                "sell_call": p["selling"]["reason"] if p["selling"] else None,
                "sell_signal": p["selling"]["signal_day"] if p["selling"] else None,
                "sold_value": p["sold_value"],
                **money(value + p["sold_value"] - p["cost"], p["costs"] + sell_cost),
            }
        )
    calls = [
        {
            **label(b["key"]),
            **b,
            "planned_size": min(rules.weight(b["p_gain"]) * worth, book["cash"]),
            "days_to_fill": (
                min(rules.weight(b["p_gain"]) * worth, book["cash"])
                / (CAPACITY_SHARE * b["turnover"])
                if b["turnover"]
                else None
            ),
        }
        for b in book["pending_buy"]
    ]
    return {
        "rules": asdict(rules),
        "rules_text": rules.describe(),
        "started": book["started"],
        "last_day": book["last_day"],
        "open": sorted(open_, key=lambda p: p["buy_day"] or "9999", reverse=True),
        "buy_calls": calls,
        "closed": closed,
        "missed": book["missed"],
        "curve": book["curve"],
        "summary": summary(book),
        "target_quarter": GAIN_BAR,
    }


def adopt(book: dict[str, Any] | None, rules: Rules) -> dict[str, Any]:
    """The live book to carry on: a fresh one when there is none or it predates the portfolio
    format; otherwise the same book, switched to `rules` while it has sold nothing yet."""
    if not book or book.get("kind") != "portfolio":
        return new_book(rules)
    if not book["closed"] and book["rules"] != asdict(rules):
        return {**book, "rules": asdict(rules)}
    return book
