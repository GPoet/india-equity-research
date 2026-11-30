"""Company events that can move a small stock, from NSE's filings: insiders buying or selling
in the market (SEBI insider-trading disclosures) and new orders or contracts (Regulation 30
announcements). Each event counts from the day after it was filed, so a signal on a date only
uses what was public by that date's close.

BSE-only companies are not covered (their rows get no value, not zero)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from eqr.nse_client import NseClient, NseError

log = logging.getLogger(__name__)

WINDOW_DAYS = 90  # calendar days of events behind each signal (about a quarter)
HISTORY_TTL = 365 * 24 * 3600  # past windows never change
RECENT_TTL = 6 * 3600
INSIDERS = {"Promoters", "Promoter Group", "Director", "Key Managerial Personnel"}
ORDER_KINDS = {"Bagging/Receiving of orders/contracts", "Awarding of order(s)/contract(s)"}
CATALYST_FEATURES = ("insider_buy_90", "insider_sell_90", "promoter_buys_90", "orders_90")


@dataclass(frozen=True)
class Event:
    symbol: str
    known: date  # first day the event can be used (the day after filing)
    kind: str  # "insider_buy" | "insider_sell" | "order"
    value: float  # rupees for insider trades, 1 for an order
    promoter: bool = False
    text: str = ""
    url: str | None = None


def _day(s: Any) -> date | None:
    """'31-Jan-2024 21:54' / '31-Jan-2024' / '02-Jun-2025 10:01:02' -> date."""
    if not isinstance(s, str) or not s.strip():
        return None
    head = s.strip().split(" ")[0]
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(head, fmt).date()
        except ValueError:
            continue
    return None


def _num(x: Any) -> float | None:
    try:
        v = float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def parse_insider(rows: list[dict[str, Any]]) -> list[Event]:
    """Market purchases and sales by promoters, directors and key managers (ESOPs, pledges,
    gifts and preferential allotments are not market signals)."""
    out = []
    for r in rows:
        if r.get("personCategory") not in INSIDERS:
            continue
        mode = r.get("acqMode")
        kind = {"Market Purchase": "insider_buy", "Market Sale": "insider_sell"}.get(mode)
        filed = _day(r.get("date")) or _day(r.get("intimDt"))
        value = _num(r.get("secVal"))
        sym = r.get("symbol")
        if kind is None or filed is None or value is None or value <= 0 or not sym:
            continue
        promoter = r.get("personCategory") in {"Promoters", "Promoter Group"}
        out.append(
            Event(
                symbol=sym,
                known=filed + timedelta(days=1),
                kind=kind,
                value=value,
                promoter=promoter,
                text=f"{r.get('personCategory')}: {r.get('acqName') or ''}".strip(),
            )
        )
    return out


def parse_orders(rows: list[dict[str, Any]]) -> list[Event]:
    out = []
    for r in rows:
        if r.get("desc") not in ORDER_KINDS:
            continue
        filed = _day(r.get("an_dt")) or _day(r.get("sort_date"))
        sym = r.get("symbol")
        if filed is None or not sym:
            continue
        url = r.get("attchmntFile")
        out.append(
            Event(
                symbol=sym,
                known=filed + timedelta(days=1),
                kind="order",
                value=1.0,
                text=(r.get("attchmntText") or "")[:300],
                url=url if isinstance(url, str) and url.startswith("https://") else None,
            )
        )
    return out


def _windows(start: date, end: date, days: int) -> list[tuple[date, date]]:
    out, d = [], start
    while d <= end:
        e = min(d + timedelta(days=days - 1), end)
        out.append((d, e))
        d = e + timedelta(days=1)
    return out


def _get(client: NseClient, path: str, end: date) -> list[dict[str, Any]]:
    ttl = RECENT_TTL if end >= date.today() - timedelta(days=3) else HISTORY_TTL
    d = client.get_json(path, ttl=ttl)
    rows = d.get("data") if isinstance(d, dict) else d
    return rows if isinstance(rows, list) else []


class IncompleteFetch(RuntimeError):
    """Some windows could not be read: their days are unknown, not quiet."""


def fetch_events(client: NseClient, start: date, end: date) -> list[Event]:
    """Every insider market trade and order announcement filed between start and end. Raises
    IncompleteFetch if any window failed (successful windows stay in the download cache, so a
    retry only asks for the missing ones)."""
    events: list[Event] = []
    failed: list[str] = []
    for a, b in _windows(start, end, 31):
        for index in ("equities", "sme"):
            path = f"corporates-pit?index={index}&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}"
            try:
                events.extend(parse_insider(_get(client, path, b)))
            except (NseError, ValueError) as exc:
                log.warning("Insider trades %s %s-%s unavailable: %s", index, a, b, exc)
                failed.append(f"insider {index} {a}")
    for a, b in _windows(start, end, 7):
        for index in ("equities", "sme"):
            path = (
                f"corporate-announcements?index={index}&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}"
            )
            try:
                events.extend(parse_orders(_get(client, path, b)))
            except (NseError, ValueError) as exc:
                log.warning("Announcements %s %s-%s unavailable: %s", index, a, b, exc)
                failed.append(f"announcements {index} {a}")
    if failed:
        raise IncompleteFetch(f"{len(failed)} filing windows unreadable, e.g. {failed[:3]}")
    return events


def to_frame(events: list[Event]) -> pd.DataFrame:
    cols = ["symbol", "known", "kind", "value", "promoter", "text", "url"]
    if not events:
        return pd.DataFrame(columns=cols)
    return pd.DataFrame([e.__dict__ for e in events], columns=cols).drop_duplicates()


def _window_sum(
    rows_key: np.ndarray, rows_day: np.ndarray, ev: pd.DataFrame, weight: np.ndarray
) -> np.ndarray:
    """Per row: the sum of `weight` over that stock's events known in (day - WINDOW, day]."""
    out = np.zeros(len(rows_key), dtype="float64")
    if ev.empty:
        return out
    ev = ev.assign(w=weight).sort_values(["symbol", "known"])
    by_sym = {
        s: (g["known"].to_numpy(dtype="datetime64[D]"), np.concatenate([[0.0], g["w"].cumsum()]))
        for s, g in ev.groupby("symbol", sort=False)
    }
    order = np.argsort(rows_key, kind="stable")
    keys_sorted = rows_key[order]
    bounds = np.flatnonzero(np.r_[True, keys_sorted[1:] != keys_sorted[:-1], True])
    for i in range(len(bounds) - 1):
        idx = order[bounds[i] : bounds[i + 1]]
        hit = by_sym.get(keys_sorted[bounds[i]])
        if hit is None:
            continue
        known, cum = hit
        d = rows_day[idx]
        hi = np.searchsorted(known, d, side="right")
        lo = np.searchsorted(known, d - np.timedelta64(WINDOW_DAYS, "D"), side="right")
        out[idx] = cum[hi] - cum[lo]
    return out


def features(
    rows: pd.DataFrame, events: pd.DataFrame, covered: tuple[date, date] | None
) -> pd.DataFrame:
    """Catalyst signals for each (key, day) row. NSE rows from `covered` start + WINDOW_DAYS
    to the day after its end get values (0 = nothing filed); BSE-only rows and days outside the
    read filings stay empty (unknown)."""
    keys = rows["key"].astype(str).to_numpy()
    days = pd.to_datetime(rows["day"]).to_numpy(dtype="datetime64[D]")
    turnover = rows["avg_turnover"].to_numpy(dtype="float64")
    ev = events.copy()
    if not ev.empty:
        ev["known"] = pd.to_datetime(ev["known"])
    buys = ev[ev["kind"] == "insider_buy"]
    sells = ev[ev["kind"] == "insider_sell"]
    orders = ev[ev["kind"] == "order"]
    scale = np.where(turnover > 0, turnover * 63, np.nan)  # a quarter of normal trading
    out = pd.DataFrame(index=rows.index)
    out["insider_buy_90"] = np.log1p(
        _window_sum(keys, days, buys, buys["value"].to_numpy()) / scale
    )
    out["insider_sell_90"] = np.log1p(
        _window_sum(keys, days, sells, sells["value"].to_numpy()) / scale
    )
    pb = buys[buys["promoter"].astype(bool)]
    out["promoter_buys_90"] = _window_sum(keys, days, pb, np.ones(len(pb)))
    out["orders_90"] = _window_sum(keys, days, orders, np.ones(len(orders)))
    ok = ~pd.Series(keys).str.startswith("BSE:").to_numpy()
    if covered is not None:
        first = np.datetime64(covered[0] + timedelta(days=WINDOW_DAYS), "D")
        last = np.datetime64(covered[1] + timedelta(days=1), "D")  # filed on the last day
        ok &= (days >= first) & (days <= last)
    else:
        ok &= False
    out.loc[~ok, list(CATALYST_FEATURES)] = np.nan
    return out


def recent(events: pd.DataFrame, symbol: str, day: date, limit: int = 5) -> list[dict[str, Any]]:
    """The events behind a stock's catalyst signals on `day`, newest first (for display)."""
    if events.empty:
        return []
    known = pd.to_datetime(events["known"]).dt.date
    sel = events[
        (events["symbol"] == symbol) & (known <= day) & (known > day - timedelta(days=WINDOW_DAYS))
    ]
    out = []
    for r in sel.sort_values("known", ascending=False).head(limit).itertuples():
        out.append(
            {
                "kind": r.kind,
                "filed": (pd.Timestamp(r.known).date() - timedelta(days=1)).isoformat(),
                "value": float(r.value) if r.kind != "order" else None,
                "promoter": bool(r.promoter),
                "text": r.text,
                "url": r.url,
            }
        )
    return out


HISTORY_START = date(2021, 1, 1)


Covered = tuple[date, date]  # first and last day whose filings were all read


def update(path: Path, client: NseClient, today: date) -> tuple[pd.DataFrame, Covered]:
    """Load the saved events, fetch what was filed since (re-reading the last week, which NSE
    can still add to), save, and return (events, days covered). Raises IncompleteFetch without
    saving when any window fails, so a gap is never stored as a quiet stretch."""
    if path.exists():
        saved = pd.read_pickle(path)
        events, (first, last) = saved["events"], saved["covered"]
        start = max(last - timedelta(days=8), first)
    else:
        events, first, start = to_frame([]), HISTORY_START, HISTORY_START
    fresh = to_frame(fetch_events(client, start, today))
    if not fresh.empty:
        events = pd.concat([events, fresh], ignore_index=True).drop_duplicates(
            ["symbol", "known", "kind", "value", "text"]
        )
    covered = (first, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.to_pickle({"events": events, "covered": covered}, path)
    return events, covered


def load(path: Path) -> tuple[pd.DataFrame | None, Covered | None]:
    if not path.exists():
        return None, None
    saved = pd.read_pickle(path)
    return saved["events"], saved["covered"]
