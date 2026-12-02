from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from eqr.gems.catalysts import Event, features, parse_insider, parse_orders, recent, to_frame
from eqr.gems.daily import earnings
from eqr.gems.model import COSTS, TAX
from eqr.gems.paper import Rules, money, new_book, step, summary, view

D = [date(2025, 1, 1) + timedelta(days=i) for i in range(120)]


def px(**closes: float) -> dict[str, tuple[float, float]]:
    return {k: (v, float(np.log(v))) for k, v in closes.items()}


def call(key: str, p: float = 0.5) -> dict:
    return {"key": key, "p_gain": p, "p_crash": 0.1, "turnover": 5e7}


def test_call_fills_at_next_close_and_target_sells_a_day_later():
    rules = Rules("t", picks_per_day=1, max_open=5, target=0.25, stop=-0.2, max_days=63)
    b = step(new_book(rules), D[0], px(A=100), [call("A")])
    assert b["pending_buy"][0]["key"] == "A" and not b["open"]  # known only after the close
    b = step(b, D[1], px(A=102), [])
    assert b["open"][0]["price"] == 102 and b["open"][0]["day"] == D[1].isoformat()
    b = step(b, D[2], px(A=130), [])  # +27.5%: the call to sell is made at this close
    assert b["pending_sell"][0]["reason"] == "target reached"
    b = step(b, D[3], px(A=128), [])
    t = b["closed"][0]
    assert (t["buy_price"], t["sell_price"], t["sell_day"]) == (102, 128, D[3].isoformat())
    assert t["gross"] == pytest.approx(128 / 102 - 1)
    assert not b["open"] and not b["pending_sell"]


def test_stop_loss_and_time_exit():
    rules = Rules("t", picks_per_day=2, max_open=5, target=None, stop=-0.2, max_days=3)
    b = step(new_book(rules), D[0], px(A=100, B=100), [call("A"), call("B")])
    b = step(b, D[1], px(A=100, B=100), [])
    b = step(b, D[2], px(A=79, B=101), [])
    assert [s["reason"] for s in b["pending_sell"]] == ["stop loss"]
    b = step(b, D[3], px(A=78, B=101), [])
    b = step(b, D[4], px(B=103), [])  # B held 3 trading days
    assert b["pending_sell"][0] == {
        "key": "B",
        "signal_day": D[4].isoformat(),
        "reason": "a quarter is up",
    }


def test_untraded_stock_is_not_bought_and_sale_waits_for_a_trade():
    rules = Rules("t", picks_per_day=1, max_open=5, target=0.1, max_days=63)
    b = step(new_book(rules), D[0], px(A=100), [call("A")])
    b = step(b, D[1], px(), [])  # A did not trade: no fill
    assert not b["open"] and b["missed"] == 1
    b = step(b, D[2], px(A=100), [call("A")])
    b = step(b, D[3], px(A=100), [])
    b = step(b, D[4], px(A=120), [])
    b = step(b, D[5], px(), [])  # sale pending until A trades
    assert b["pending_sell"] and not b["closed"]
    b = step(b, D[6], px(A=118), [])
    assert b["closed"][0]["sell_price"] == 118


def test_trailing_rule_rides_past_target_and_sells_on_the_fall():
    rules = Rules("t", picks_per_day=1, max_open=5, target=0.25, trail=0.1, max_days=63)
    b = step(new_book(rules), D[0], px(A=100), [call("A")])
    b = step(b, D[1], px(A=100), [])
    for i, p in enumerate([130, 150, 140], start=2):  # 140 is 6.7% off the 150 peak: hold
        b = step(b, D[i], px(A=p), [])
    assert not b["pending_sell"]
    b = step(b, D[5], px(A=134), [])  # 10.7% off the peak
    assert b["pending_sell"][0]["reason"] == "fell back from the peak"


def test_open_slots_and_no_double_buys():
    rules = Rules("t", picks_per_day=3, max_open=2)
    b = step(new_book(rules), D[0], px(A=1, B=1, C=1), [call("A"), call("B"), call("C")])
    assert [c["key"] for c in b["pending_buy"]] == ["A", "B"]
    b = step(b, D[1], px(A=1, B=1, C=1), [call("A"), call("C")])
    assert len(b["open"]) == 2 and b["pending_buy"] == []


def test_money_taxes_only_profit_after_costs():
    win = money(0.30, 100_000)
    assert win["costs"] == pytest.approx(100_000 * COSTS)
    assert win["tax"] == pytest.approx(TAX * (30_000 - 100_000 * COSTS))
    assert win["pat"] == pytest.approx((30_000 - 1_500) * (1 - TAX))
    loss = money(-0.10, 100_000)
    assert loss["tax"] == 0 and loss["pat"] == pytest.approx(-11_500)


def test_summary_sets_losses_off_within_a_financial_year():
    rules = Rules("t", max_open=10)
    trades = [
        {"gross": 0.30, "buy_day": "2025-04-02", "sell_day": "2025-06-01", "held": 40},
        {"gross": -0.20, "buy_day": "2025-05-02", "sell_day": "2025-07-01", "held": 40},
        {"gross": 0.10, "buy_day": "2026-01-02", "sell_day": "2026-04-02", "held": 60},  # next FY
    ]
    s = summary(trades, rules)
    fy26 = (30_000 - 1_500) + (-20_000 - 1_500)
    fy27 = 10_000 - 1_500
    assert s["tax"] == pytest.approx(TAX * fy26 + TAX * fy27)
    assert s["tax_by_fy"] == pytest.approx({"FY26": TAX * fy26, "FY27": TAX * fy27})
    assert s["pat"] == pytest.approx(fy26 + fy27 - s["tax"])
    assert s["return_on_capital"] == pytest.approx(s["pat"] / 1_000_000)


def test_view_marks_open_positions_and_names_them():
    rules = Rules("t", picks_per_day=1)
    b = step(new_book(rules), D[0], px(A=100), [call("A")])
    b = step(b, D[1], px(A=100), [])
    b = step(b, D[2], px(A=110), [])
    v = view(b, {"A": {"name": "Alpha Ltd", "ticker": "ALPHA"}})
    o = v["open"][0]
    assert (o["name"], o["ticker"], o["last_price"]) == ("Alpha Ltd", "ALPHA", 110)
    assert o["gross"] == pytest.approx(0.10)
    assert "Buy the top 1" in v["rules_text"]


def test_parse_insider_keeps_insider_market_trades_only():
    rows = [
        {
            "symbol": "A",
            "personCategory": "Promoters",
            "acqMode": "Market Purchase",
            "secVal": "500000",
            "date": "31-Jan-2024 21:54",
            "acqName": "X",
        },
        {
            "symbol": "A",
            "personCategory": "Director",
            "acqMode": "Market Sale",
            "secVal": "1,000",
            "date": "02-Feb-2024 10:00",
        },
        {
            "symbol": "B",
            "personCategory": "Employees/Designated Employees",
            "acqMode": "Market Purchase",
            "secVal": "9",
        },
        {
            "symbol": "C",
            "personCategory": "Promoter Group",
            "acqMode": "ESOP",
            "secVal": "9",
            "date": "01-Jan-2024",
        },
        {
            "symbol": "D",
            "personCategory": "Promoters",
            "acqMode": "Market Purchase",
            "secVal": "-",
            "date": "01-Jan-2024",
        },
    ]
    ev = parse_insider(rows)
    assert [(e.symbol, e.kind, e.value, e.promoter, e.known) for e in ev] == [
        ("A", "insider_buy", 500000.0, True, date(2024, 2, 1)),
        ("A", "insider_sell", 1000.0, False, date(2024, 2, 3)),
    ]


def test_parse_orders():
    rows = [
        {
            "symbol": "K",
            "desc": "Bagging/Receiving of orders/contracts",
            "an_dt": "02-Jun-2025 10:01:02",
            "attchmntText": "order",
            "attchmntFile": "https://nse/x.pdf",
        },
        {
            "symbol": "K",
            "desc": "Action(s) taken or orders passed",
            "an_dt": "02-Jun-2025 10:01:02",
        },
    ]
    ev = parse_orders(rows)
    assert len(ev) == 1 and ev[0].known == date(2025, 6, 3) and ev[0].url == "https://nse/x.pdf"


def test_catalyst_windows_and_coverage():
    ev = to_frame(
        [
            Event("A", date(2024, 3, 1), "order", 1.0),
            Event("A", date(2024, 5, 1), "order", 1.0),
            Event("A", date(2024, 5, 1), "insider_buy", 6.3e6, promoter=True),
        ]
    )
    rows = pd.DataFrame(
        {
            "key": ["A", "A", "A", "B", "BSE:1", "A"],
            "day": [
                date(2024, 2, 29),
                date(2024, 3, 1),
                date(2024, 5, 2),
                date(2024, 5, 2),
                date(2024, 5, 2),
                date(2024, 7, 25),
            ],
            "avg_turnover": [1e6] * 6,
        }
    )
    f = features(rows, ev, (date(2023, 1, 1), date(2024, 12, 31)))
    assert f["orders_90"].tolist()[:4] == [0, 1, 2, 0]
    assert f["orders_90"].iloc[5] == 1  # the March order has left the 90-day window
    assert f["promoter_buys_90"].iloc[2] == 1
    assert f["insider_buy_90"].iloc[2] == pytest.approx(np.log1p(6.3e6 / 6.3e7))
    assert f.iloc[4].isna().all()  # BSE-only: not covered, so unknown rather than zero
    early = features(rows, ev, (date(2024, 2, 1), date(2024, 5, 1)))
    assert early.iloc[0].isna().all()  # under 90 days of filings behind it: unknown
    assert early.iloc[2].notna().all()  # 2 May: filings read through 1 May
    assert early.iloc[5].isna().all()  # after the last day read: unknown, not quiet
    assert recent(ev, "A", date(2024, 5, 2))[0]["filed"] == "2024-04-30"


def test_earnings_acceleration():
    q = [
        {"period_end": "2024-06-30", "revenue": 100, "profit": 10},
        {"period_end": "2024-09-30", "revenue": 100, "profit": 10},
        {"period_end": "2025-06-30", "revenue": 120, "profit": 12},
        {"period_end": "2025-09-30", "revenue": 150, "profit": 20},
    ]
    e = earnings({"quarters": q})
    assert e["period_end"] == "2025-09-30"
    assert e["profit_yoy"] == pytest.approx(1.0) and e["profit_yoy_before"] == pytest.approx(0.2)
    assert e["revenue_yoy"] == pytest.approx(0.5) and e["accelerating"] is True
    assert earnings({"quarters": q[:1]}) is None
    neg = [dict(x, profit=-5) if x["period_end"] == "2024-09-30" else x for x in q]
    assert earnings({"quarters": neg})["profit_yoy"] is None  # no growth rate off a loss


def test_simulate_from_frames_skips_thin_stocks():
    from eqr.gems.paper import MIN_TURNOVER, simulate

    days = D[:5]
    prices = pd.DataFrame(
        [
            {"day": d, "key": k, "close": c, "lp": float(np.log(c)), "volume": 10}
            for d, cs in zip(
                days, [(100, 50), (100, 50), (130, 50), (131, 50), (131, 50)], strict=True
            )
            for k, c in zip(("A", "THIN"), cs, strict=True)
        ]
    )
    scored = pd.DataFrame(
        [
            {
                "day": days[0],
                "key": "THIN",
                "p_gain": 0.9,
                "p_crash": 0.1,
                "avg_turnover": MIN_TURNOVER / 2,
            },
            {
                "day": days[0],
                "key": "A",
                "p_gain": 0.5,
                "p_crash": 0.1,
                "avg_turnover": MIN_TURNOVER,
            },
        ]
    )
    book = simulate(prices, scored, Rules("t", picks_per_day=1, target=0.25))
    assert [t["key"] for t in book["closed"]] == ["A"]
    assert book["closed"][0]["sell_day"] == days[3].isoformat()


def test_failed_window_is_not_saved_as_quiet(tmp_path, monkeypatch):
    from eqr.gems import catalysts
    from eqr.nse_client import NseError

    class Flaky:
        def get_json(self, path, ttl=0):
            if "sme" in path and "announcements" in path:
                raise NseError("reset")
            return []

    with pytest.raises(catalysts.IncompleteFetch):
        catalysts.update(tmp_path / "e.pkl.xz", Flaky(), date(2021, 2, 1))
    assert not (tmp_path / "e.pkl.xz").exists()


def test_grok_final_result_skips_status_lines():
    from eqr.gems.chatter import final_result

    out = '{"type":"status","message":"Auth ok"}\n\n{"text":"{\\"sentiment\\":\\"none\\"}","total_cost_usd":1.1}\n'
    assert final_result(out)["total_cost_usd"] == 1.1
    with pytest.raises(RuntimeError):
        final_result('{"type":"status"}')
