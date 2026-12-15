from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest

from eqr.gems.catalysts import Event, features, parse_insider, parse_orders, recent, to_frame
from eqr.gems.daily import earnings
from eqr.gems.model import COSTS, GAIN_BAR, TAX
from eqr.gems.paper import (
    CAPITAL,
    MIN_TURNOVER,
    Rules,
    adopt,
    equity,
    money,
    new_book,
    quarters,
    step,
    summary,
    view,
)

D = [date(2025, 1, 1) + timedelta(days=i) for i in range(400)]
BIG = 1e9  # shares traded: so much that the 5% limit never binds
SLOT = CAPITAL / 5  # an equal slice


def px(vol: float = BIG, **closes: float) -> dict[str, tuple[float, float, float, float]]:
    return {k: (v, float(np.log(v)), vol, 0.01) for k, v in closes.items()}


def call(key: str, p: float = 0.6, turnover: float = 1e9) -> dict:
    return {"key": key, "p_gain": p, "p_crash": 0.1, "turnover": turnover}


def rules(**kw) -> Rules:
    return Rules("t", **{"min_odds": 0.5, "sizing": "equal", **kw})


def test_call_fills_at_next_close_and_target_sells_a_day_later():
    b = step(new_book(rules(target=0.25)), D[0], px(A=100), [call("A")])
    assert b["pending_buy"][0]["key"] == "A" and not b["open"]  # known only after the close
    b = step(b, D[1], px(A=102), [])
    pos = b["open"][0]
    assert pos["cost"] == pytest.approx(SLOT) and not pos["building"]
    assert b["cash"] == pytest.approx(CAPITAL - SLOT * (1 + COSTS / 2))
    b = step(b, D[2], px(A=130), [])
    assert b["open"][0]["selling"]["reason"] == "target reached"
    b = step(b, D[3], px(A=128), [])
    t = b["closed"][0]
    assert (t["buy_price"], t["sell_price"], t["size"]) == (
        pytest.approx(102),
        pytest.approx(128),
        pytest.approx(SLOT),
    )
    assert t["gross"] == pytest.approx(128 / 102 - 1)
    assert t["costs"] == pytest.approx(SLOT * COSTS / 2 + SLOT * 128 / 102 * COSTS / 2)
    assert b["cash"] == pytest.approx(CAPITAL + t["pnl"] - t["costs"])
    assert equity(b) == pytest.approx(b["cash"]) and not b["open"]


def test_thin_stock_is_bought_over_several_sessions_at_the_average_price():
    # 1 lakh shares at Rs 10 = Rs 10 lakh traded a day: 5% = Rs 50,000 a session
    b = step(new_book(rules()), D[0], px(A=10), [call("A")])
    for i, price in enumerate([10, 11, 12, 13, 14], start=1):
        b = step(b, D[i], px(vol=100_000, A=price), [])
    pos = b["open"][0]
    assert pos["buy_sessions"] == 5 and not pos["building"]
    # 5% of each day's value: 5,000 shares x price = 50k, 55k, 60k, 65k, 70k
    assert pos["cost"] == pytest.approx(300_000)
    assert pos["cost"] < SLOT  # the stock could not take a full slice in five sessions
    shares = 5_000 * 5  # the same 5,000 shares each session
    assert pos["cost"] / pos["shares"] == pytest.approx(300_000 / shares)


def test_thin_stock_is_sold_over_several_sessions():
    b = step(new_book(rules(target=0.25)), D[0], px(A=100), [call("A")])
    b = step(b, D[1], px(A=100), [])  # bought in one go (liquid that day)
    b = step(b, D[2], px(A=130), [])  # sell call
    # 2,000 shares at Rs 130 = Rs 2.6 lakh traded: 5% = Rs 13,000 a session
    b = step(b, D[3], px(vol=2_000, A=130), [])
    assert b["open"] and b["open"][0]["sell_sessions"] == 1 and not b["closed"]
    for i in range(4, 60):
        b = step(b, D[i], px(vol=2_000, A=130), [])
        if b["closed"]:
            break
    t = b["closed"][0]
    assert t["sell_sessions"] > 5 and t["sell_price"] == pytest.approx(130)


def test_at_most_five_positions_one_new_buy_a_day_and_only_strong_calls():
    b = new_book(rules())
    names = [f"S{i}" for i in range(8)]
    for i in range(10):
        b = step(b, D[i], px(**{n: 10 for n in names}), [call(n) for n in names])
    assert len(b["open"]) == 5 and b["pending_buy"] == []
    weak = step(new_book(rules()), D[0], px(A=10), [call("A", p=0.49)])
    assert weak["pending_buy"] == []  # below the odds bar: stays in cash


def test_conviction_sizing_is_bigger_for_stronger_calls():
    r = Rules("t", min_odds=0.4, sizing="conviction", max_weight=0.35)
    assert r.weight(0.4) == pytest.approx(0.2) and r.weight(0.6) == pytest.approx(0.3)
    assert r.weight(0.9) == pytest.approx(0.35)
    b = step(new_book(r), D[0], px(A=10), [call("A", p=0.6)])
    b = step(b, D[1], px(A=10), [])
    assert b["open"][0]["cost"] == pytest.approx(0.3 * CAPITAL)


def test_stop_loss_and_time_exit():
    b = step(new_book(rules(target=None, max_days=3)), D[0], px(A=100), [call("A")])
    b = step(b, D[1], px(A=100, B=100), [call("B")])
    b = step(b, D[2], px(A=79, B=100), [])
    assert b["open"][0]["selling"]["reason"] == "stop loss"
    b = step(b, D[3], px(A=78, B=101), [])
    assert [t["reason"] for t in b["closed"]] == ["stop loss"]
    b = step(b, D[4], px(B=103), [])
    b = step(b, D[5], px(B=103), [])
    assert b["open"][0]["selling"] == {"reason": "a quarter is up", "signal_day": D[5].isoformat()}


def test_untraded_stock_is_dropped_after_its_buying_window():
    b = step(new_book(rules()), D[0], px(A=100), [call("A")])
    for i in range(1, 6):
        b = step(b, D[i], px(), [])  # A never trades
    assert not b["open"] and b["missed"] == 1 and b["cash"] == CAPITAL


def test_trailing_rule_rides_past_target_and_sells_on_the_fall():
    b = step(new_book(rules(target=0.25, trail=0.1)), D[0], px(A=100), [call("A")])
    b = step(b, D[1], px(A=100), [])
    for i, p in enumerate([130, 150, 140], start=2):
        b = step(b, D[i], px(A=p), [])
    assert not b["open"][0]["selling"]
    b = step(b, D[5], px(A=134), [])
    assert b["open"][0]["selling"]["reason"] == "fell back from the peak"


def test_money_taxes_only_profit_after_costs():
    win = money(30_000, 1_500)
    assert win["tax"] == pytest.approx(TAX * 28_500) and win["pat"] == pytest.approx(
        28_500 * (1 - TAX)
    )
    loss = money(-10_000, 1_500)
    assert loss["tax"] == 0 and loss["pat"] == pytest.approx(-11_500)


def test_summary_sets_losses_off_within_a_financial_year():
    b = new_book(rules())
    b["closed"] = [
        {
            "gross": 0.30,
            "pnl": 30_000,
            "costs": 1_500,
            "size": 1e5,
            "buy_day": "2025-04-02",
            "sell_day": "2025-06-01",
            "held": 40,
        },
        {
            "gross": -0.20,
            "pnl": -20_000,
            "costs": 1_500,
            "size": 1e5,
            "buy_day": "2025-05-02",
            "sell_day": "2025-07-01",
            "held": 40,
        },
        {
            "gross": 0.10,
            "pnl": 20_000,
            "costs": 3_000,
            "size": 2e5,
            "buy_day": "2026-01-02",
            "sell_day": "2026-04-02",
            "held": 60,
        },
    ]
    s = summary(b)
    fy26, fy27 = 28_500 - 21_500, 17_000
    assert s["tax_by_fy"] == pytest.approx({"FY26": TAX * fy26, "FY27": TAX * fy27})
    assert s["pat"] == pytest.approx(fy26 + fy27 - s["tax"])


def test_quarters_measure_portfolio_growth_against_the_bar():
    curve = [[D[i].isoformat(), 2_000_000 * (1 + 0.005 * i)] for i in range(0, 200)]
    qs = quarters(curve, 2_000_000)
    assert [q["quarter"] for q in qs] == ["2025 Q1", "2025 Q2", "2025 Q3"]
    assert qs[0]["growth"] == pytest.approx(curve[89][1] / 2_000_000 - 1)
    assert qs[0]["met"] == (qs[0]["growth"] >= GAIN_BAR)
    assert qs[2]["partial"]


def test_view_shows_size_volume_day_move_and_status():
    b = step(new_book(rules()), D[0], px(A=100), [call("A")])
    b = step(b, D[1], px(A=100), [])
    b = step(b, D[2], {"A": (110.0, float(np.log(110)), 5000.0, 0.10)}, [])
    v = view(b, {"A": {"name": "Alpha Ltd", "ticker": "ALPHA"}})
    o = v["open"][0]
    assert (o["name"], o["last_price"], o["volume"], o["change"]) == (
        "Alpha Ltd",
        110,
        5000.0,
        0.10,
    )
    assert o["size"] == pytest.approx(SLOT) and o["value"] == pytest.approx(SLOT * 1.1)
    assert o["status"] == "holding" and o["gross"] == pytest.approx(0.1)
    assert "At most 5 positions" in v["rules_text"]


def test_adopt_replaces_old_books_and_keeps_a_trading_record():
    old = {"rules": {}, "open": [], "closed": []}
    assert adopt(old, rules())["kind"] == "portfolio"
    b = new_book(rules(min_odds=0.6))
    assert adopt(b, rules())["rules"]["min_odds"] == 0.5  # nothing sold: takes the new rule
    b["closed"] = [{"gross": 0.1}]
    assert adopt(b, rules())["rules"]["min_odds"] == 0.6  # has a record: keeps its rule


def test_simulate_from_frames_skips_thin_stocks():
    from eqr.gems.paper import simulate

    days = D[:5]
    closes = [(100, 50), (100, 50), (130, 50), (131, 50), (131, 50)]
    prices = pd.DataFrame(
        [
            {"day": d, "key": k, "close": c, "lp": float(np.log(c)), "volume": BIG, "r": 0.0}
            for d, cs in zip(days, closes, strict=True)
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
            {"day": days[0], "key": "A", "p_gain": 0.6, "p_crash": 0.1, "avg_turnover": 1e9},
        ]
    )
    book = simulate(prices, scored, rules(target=0.25))
    assert [t["key"] for t in book["closed"]] == ["A"]
    assert book["closed"][0]["sell_day"] == days[3].isoformat()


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


def test_grok_answer_takes_the_last_full_object_in_the_text():
    from eqr.gems.chatter import answer

    text = '{"note": "searching"}\n\n{"sentiment": "bullish", "mentions_14d": 3}'
    assert answer({"text": text})["sentiment"] == "bullish"
    assert answer({"text": "x", "structured_output": {"sentiment": "none"}})["sentiment"] == "none"
    with pytest.raises(RuntimeError):
        answer({"text": "no json here"})
