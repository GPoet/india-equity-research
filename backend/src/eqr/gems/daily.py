"""Daily gem scoring: extend the price history with new trading days, compute today's signals,
and rank every eligible stock by the tested model's odds of clearing the quarterly bar."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from eqr.cache import Cache
from eqr.gems.model import GemModel, rank_score
from eqr.gems.panel import build_panel
from eqr.gems.paper import CAPACITY_SHARE
from eqr.nse_client import NseClient

KEEP = 100  # gems carried to the site, so its filters still leave a full list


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


def scored(model: GemModel, rows: pd.DataFrame) -> pd.DataFrame:
    """Rows with the model's odds. Signals the model uses but the rows lack (filings were
    unavailable) are left empty, which the model treats as unknown."""
    out = rows.copy()
    for col in model.features:
        if col not in out:
            out[col] = np.nan
    out[["p_gain", "p_crash"]] = model.score(out)
    out["rank"] = rank_score(out)
    return out


def score(
    today: pd.DataFrame,
    model: GemModel,
    names: dict[str, dict[str, Any]],
    scan_rows: dict[str, dict[str, Any]],
    extras: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Top gems among one day's eligible rows. `names`: key -> {name, ticker, link};
    `scan_rows`: key -> the daily scan's row (valuation and red flags); `extras`: key -> more
    fields for the site (catalysts, earnings, X chatter)."""
    if today.empty:
        return []
    today = scored(model, today)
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
                **{
                    c: (float(getattr(r, c)) if pd.notna(getattr(r, c)) else None)
                    for c in ("insider_buy_90", "insider_sell_90", "promoter_buys_90", "orders_90")
                    if hasattr(r, c)
                },
                **(extras or {}).get(key, {}),
            }
        )
    return out


def _yoy(rows: dict[str, dict[str, Any]], end: str, field: str) -> float | None:
    """Growth of `field` for the period ending `end` over the same period a year earlier.
    None when either is missing, or the earlier one is not a positive base."""
    d = date.fromisoformat(end)
    try:
        prior = d.replace(year=d.year - 1).isoformat()
    except ValueError:  # 29 Feb
        prior = (d - timedelta(days=365)).isoformat()
    now, then = rows.get(end, {}).get(field), rows.get(prior, {}).get(field)
    if now is None or then is None or then <= 0:
        return None
    return now / then - 1


def earnings(financials: dict[str, Any] | None) -> dict[str, Any] | None:
    """Latest reported period's profit and revenue growth against a year earlier, and whether
    profit growth sped up from the period before (from the scan's filings)."""
    periods = (financials or {}).get("quarters") or []
    rows = {p["period_end"]: p for p in periods if p.get("period_end")}
    ends = sorted(rows)
    if len(ends) < 2:
        return None
    last, prev = ends[-1], ends[-2]
    p_now, p_prev = _yoy(rows, last, "profit"), _yoy(rows, prev, "profit")
    r_now = _yoy(rows, last, "revenue")
    if p_now is None and r_now is None:
        return None
    return {
        "period_end": last,
        "profit_yoy": p_now,
        "profit_yoy_before": p_prev,
        "revenue_yoy": r_now,
        "accelerating": p_now is not None and p_prev is not None and p_now > p_prev and p_now > 0,
    }
