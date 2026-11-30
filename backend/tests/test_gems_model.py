from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from eqr.gems.features import FEATURES, build, daily_returns
from eqr.gems.model import COSTS, GAIN_BAR, TAX, after_tax, evaluate, fit


def test_gain_bar_is_what_20pct_after_tax_and_costs_needs() -> None:
    assert GAIN_BAR == pytest.approx(0.20 / (1 - 0.208) + 0.015, abs=1e-4)
    assert after_tax(np.array([GAIN_BAR]))[0] == pytest.approx(0.20, abs=1e-3)
    assert after_tax(np.array([-0.1]))[0] == pytest.approx(-0.1 - COSTS)  # losses not taxed
    assert TAX == 0.208


def panel(n_days=400, keys=("A", "B")):
    rows, d = [], date(2022, 1, 3)
    days = []
    while len(days) < n_days:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    rng = np.random.default_rng(0)
    for k in keys:
        price = 100.0
        for day in days:
            prev = price
            price = prev * (1 + rng.normal(0.002 if k == "A" else -0.001, 0.02))
            rows.append(
                {
                    "day": day,
                    "key": k,
                    "close": price,
                    "prev": prev,
                    "volume": 1e5,
                    "turnover": 1e7,
                    "series": "EQ",
                    "isin": "INE" + k,
                    "exchange": "NSE",
                }
            )
    return pd.DataFrame(rows), days


def test_split_days_do_not_count_as_returns() -> None:
    df, days = panel(5, keys=("A",))
    df.loc[2, "close"] = df.loc[2, "prev"] / 5  # a 1:5 split with no factor recorded
    r = daily_returns(df, {})
    assert r[2] == 0.0
    r = daily_returns(df, {("A", days[2]): 5.0})  # with the factor it is a normal day
    assert abs(r[2]) < 0.1


def test_features_use_only_the_past_and_labels_the_next_quarter() -> None:
    df, days = panel()
    out = build(df, {})
    assert set(FEATURES) <= set(out.columns)
    last = out[out["day"] == out["day"].max()]
    assert last["fwd_return"].isna().all() or (out["day"].max() <= days[-64])
    row = out[(out["key"] == "A")].iloc[-1]
    a = df[df["key"] == "A"].reset_index(drop=True)
    i = a.index[a["day"] == row["day"]][0]
    if i + 63 < len(a):
        assert row["fwd_return"] == pytest.approx(
            a.loc[i + 63, "close"] / a.loc[i, "close"] - 1, rel=1e-3
        )


def test_fit_and_evaluate_run_end_to_end() -> None:
    df, _ = panel(700, keys=tuple("ABCDEFGHIJ"))
    feats = build(df, {})
    split = feats["day"].sort_values().iloc[len(feats) // 2]
    model = fit(feats[feats["day"] < split])
    result = evaluate(model, feats[feats["day"] >= split], top_n=3)
    assert result["picks"]["n"] > 0 and 0 <= result["picks"]["hit_rate"] <= 1


def test_daily_score_ranks_and_sizes_positions() -> None:
    from eqr.gems.daily import CAPACITY_SHARE, score
    from eqr.gems.features import latest

    df, _ = panel(700, keys=tuple("ABCDEFGHIJ"))
    model = fit(build(df, {}))
    rows = score(
        latest(df, {}),
        model,
        {"A": {"name": "Alpha", "ticker": "A"}},
        {"A": {"signal": "Undervalued", "red_flags": []}},
    )
    assert rows and all(0 <= r["p_gain"] <= 1 for r in rows)
    ranks = [r["p_gain"] for r in rows]
    assert ranks == sorted(ranks, reverse=True)
    a = next(r for r in rows if r["key"] == "A")
    assert a["name"] == "Alpha" and a["signal"] == "Undervalued"
    assert a["capacity"] == pytest.approx(a["turnover"] * CAPACITY_SHARE)


def test_companies_only_drops_etfs_and_dual_listing_duplicates() -> None:
    from eqr.gems.features import companies_only

    d = date(2026, 11, 27)
    rows = pd.DataFrame(
        [
            {"day": d, "key": "ESABINDIA", "isin": "INE284A01012", "exchange": "NSE"},
            {
                "day": d,
                "key": "BSE:500133",
                "isin": "INE284A01012",
                "exchange": "BSE",
            },  # same company
            {"day": d, "key": "BSE:999", "isin": "INE999Z01011", "exchange": "BSE"},  # BSE-only
            {"day": d, "key": "GROWWPSUBK", "isin": "INF0000ETF01", "exchange": "NSE"},  # ETF
        ]
    )
    assert list(companies_only(rows)["key"]) == ["ESABINDIA", "BSE:999"]
