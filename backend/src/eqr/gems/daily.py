"""Daily gem scoring: extend the price history with new trading days, compute today's signals,
and rank every eligible stock by the tested model's odds of clearing the quarterly bar."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd

from eqr.cache import Cache
from eqr.gems.features import latest
from eqr.gems.model import GemModel, rank_score
from eqr.gems.panel import build_panel
from eqr.nse_client import NseClient

KEEP = 100  # gems carried to the site, so its filters still leave a full list
CAPACITY_SHARE = 0.05  # an order above ~5% of a day's value traded moves the price


def extend(
    panel: pd.DataFrame, nse: NseClient, bse: NseClient, cache: Cache, today: date
) -> pd.DataFrame:
    """Append trading days after the panel's last day (the raw files are cached)."""
    start = max(panel["day"]) + timedelta(days=1)
    if start > today:
        return panel
    new = build_panel(nse, bse, cache, start, today)
    if new.empty:
        return panel
    df = pd.concat([panel, new], ignore_index=True)
    for col in ("key", "series", "isin", "exchange"):
        df[col] = df[col].astype(str).astype("category")
    return df.drop_duplicates(["day", "key"], keep="last")


def score(
    panel: pd.DataFrame,
    factors: dict[tuple[str, date], float],
    model: GemModel,
    names: dict[str, dict[str, Any]],
    scan_rows: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Top gems on the panel's latest day. `names`: key -> {name, ticker, link};
    `scan_rows`: key -> the daily scan's row (valuation and red flags)."""
    today = latest(panel, factors)
    if today.empty:
        return []
    today[["p_gain", "p_crash"]] = model.score(today)
    today["rank"] = rank_score(today)
    top = today.sort_values("rank", ascending=False).head(KEEP)
    out = []
    for r in top.itertuples():
        key = str(r.key)
        info = names.get(key, {})
        scan = scan_rows.get(key, {})
        out.append(
            {
                "key": key,
                "symbol": key,
                "ticker": info.get("ticker", key.removeprefix("BSE:")),
                "name": info.get("name", key),
                "link": info.get("link"),
                "exchange": str(r.exchange),
                "series": str(r.series),
                "price": float(r.close),
                "volume": float(r.volume),
                "turnover": float(r.avg_turnover),
                "capacity": float(r.avg_turnover) * CAPACITY_SHARE,
                "p_gain": float(r.p_gain),
                "p_crash": float(r.p_crash),
                "ret_21": float(r.ret_21) if pd.notna(r.ret_21) else None,
                "ret_63": float(r.ret_63) if pd.notna(r.ret_63) else None,
                "from_high": float(r.from_high) if pd.notna(r.from_high) else None,
                "vol_surge": float(r.vol_surge) if pd.notna(r.vol_surge) else None,
                "circuits_60": float(r.circuits_60) if pd.notna(r.circuits_60) else None,
                "signal": scan.get("signal"),
                "red_flags": scan.get("red_flags", []),
            }
        )
    return out
