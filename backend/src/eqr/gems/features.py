"""Signals and outcomes for the gem model, from the daily price history.

Every signal at a date uses only prices up to that date. The outcome is the return over the
next quarter (63 trading days): did it clear the bar that 20% after tax and costs needs?"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

QUARTER = 63  # trading days
SAMPLE_EVERY = 21  # one observation a month per stock
MIN_TURNOVER = 1e6  # Rs 10 lakh a day on average
MIN_PRICE = 1.0
# A day's move beyond what the exchange allows is a split/bonus, not a return: BSE and SME
# stocks are capped at 20% a day; some NSE main-board stocks have no band, so 50% there.
CAP_BANDED = 0.205
CAP_UNBANDED = 0.5
NSE_SME = {"SM", "ST", "SZ"}
BSE_SME = {"M", "MT"}

FEATURES = (
    "ret_5",
    "ret_21",
    "ret_63",
    "ret_126",
    "ret_252",
    "from_high",
    "from_low",
    "vol_21",
    "log_turnover",
    "vol_surge",
    "circuits_60",
    "up_ratio_21",
    "log_price",
    "is_sme",
    "is_bse",
    "history",
    "breadth_63",
)


def board(exchange: pd.Series, series: pd.Series) -> tuple[pd.Series, pd.Series]:
    s = series.astype(str)
    is_bse = exchange.astype(str) == "BSE"
    is_sme = (~is_bse & s.isin(NSE_SME)) | (is_bse & s.isin(BSE_SME))
    return is_sme, is_bse


def daily_returns(df: pd.DataFrame, factors: dict[tuple[str, date], float]) -> pd.Series:
    """Log return per row, split/bonus days neutralised."""
    keys = df["key"].astype(str).to_numpy()
    days = df["day"].to_numpy()
    f = np.array(
        [factors.get((k, d), 1.0) for k, d in zip(keys, days, strict=True)], dtype="float64"
    )
    prev = df["prev"].to_numpy(dtype="float64")
    close = df["close"].to_numpy(dtype="float64")
    with np.errstate(divide="ignore", invalid="ignore"):
        move = np.where(prev > 0, close * f / prev, np.nan)
    is_sme, is_bse = board(df["exchange"], df["series"])
    cap = np.where(is_sme.to_numpy() | is_bse.to_numpy(), CAP_BANDED, CAP_UNBANDED)
    move = np.where(np.abs(move - 1) > cap, 1.0, move)  # unexplained jump: treat as no move
    return pd.Series(np.log(move), index=df.index)


def build(df: pd.DataFrame, factors: dict[tuple[str, date], float]) -> pd.DataFrame:
    """One row per (stock, sample date) with signals and, where known, the next-quarter outcome."""
    df = df.sort_values(["key", "day"]).reset_index(drop=True)
    df["r"] = daily_returns(df, factors).fillna(0.0)
    g = df.groupby("key", observed=True, sort=False)
    df["lp"] = g["r"].cumsum()
    g = df.groupby("key", observed=True, sort=False)
    for n in (5, 21, 63, 126, 252):
        df[f"ret_{n}"] = df["lp"] - g["lp"].shift(n)

    def roll(col: str, n: int, fn: str, min_periods: int) -> pd.Series:
        """Rolling statistic per stock (grouped afresh: columns are added as we go)."""
        grouped = df.groupby("key", observed=True, sort=False)[col]
        return grouped.transform(lambda s: getattr(s.rolling(n, min_periods=min_periods), fn)())

    df["from_high"] = np.exp(df["lp"] - roll("lp", 252, "max", 120)) - 1
    df["from_low"] = np.exp(df["lp"] - roll("lp", 252, "min", 120)) - 1
    df["vol_21"] = roll("r", 21, "std", 15)
    df["log_turnover"] = np.log1p(roll("turnover", 20, "mean", 10))
    df["vol_surge"] = roll("volume", 5, "mean", 3) / roll("volume", 60, "mean", 30).replace(
        0, np.nan
    )
    df["big_up"] = (df["r"] >= np.log(1.19)).astype("float32")
    df["circuits_60"] = roll("big_up", 60, "sum", 20)
    df["up"] = (df["r"] > 0).astype("float32")
    df["up_ratio_21"] = roll("up", 21, "mean", 15)
    df["log_price"] = np.log(df["close"].clip(lower=0.01))
    is_sme, is_bse = board(df["exchange"], df["series"])
    df["is_sme"], df["is_bse"] = is_sme.astype("float32"), is_bse.astype("float32")
    df["history"] = g.cumcount().clip(upper=1000)
    df["fwd"] = g["lp"].shift(-QUARTER) - df["lp"]  # next-quarter log return (NaN if unknown)
    df["avg_turnover"] = roll("turnover", 20, "mean", 10)

    days = np.sort(df["day"].unique())
    sample_days = set(days[::SAMPLE_EVERY])
    out = df[df["day"].isin(sample_days)].copy()
    out = out[
        (out["avg_turnover"] >= MIN_TURNOVER) & (out["close"] >= MIN_PRICE) & out["ret_63"].notna()
    ]
    out["breadth_63"] = out.groupby("day")["ret_63"].transform("median")  # how the whole market did
    out["fwd_return"] = np.exp(out["fwd"]) - 1
    return out[
        ["day", "key", "exchange", "series", "close", "avg_turnover", *FEATURES, "fwd_return"]
    ]
