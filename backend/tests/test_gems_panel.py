from datetime import date

from eqr.gems.panel import parse_bse_legacy

OLD = """SC_CODE,SC_NAME,SC_GROUP,SC_TYPE,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,NO_TRADES,NO_OF_SHRS,NET_TURNOV,TDCLOINDI,ISIN_CODE,TRADING_DATE,FILLER2,FILLER3
500002,ABB LTD.    ,A ,Q,2065.20,2095.00,2043.00,2091.00,2081.90,2075.80,622,5034,10426677.00,,INE117A01022,15-Mar-22,,
800001,SOME BOND ,F ,D,100,100,100,100,100,100,1,10,1000,,INE000B01011,15-Mar-22,,
590001,SOME ETF ,B ,Q,10,10,10,10,10,10,1,10,100,,INF204K01011,15-Mar-22,,
"""


def test_old_bse_file_keeps_company_shares_only() -> None:
    rows = parse_bse_legacy(OLD)
    assert list(rows) == ["BSE:500002"]
    r = rows["BSE:500002"]
    assert r["close"] == 2091.0 and r["prev"] == 2075.8 and r["isin"] == "INE117A01022"
    assert r["series"] == "A" and r["volume"] == 5034 and r["day"] == date(2022, 3, 15)


def test_no_trading_days_gives_an_empty_table() -> None:
    from eqr.gems.panel import build_panel

    class NoCalls:
        def get_bytes(self, url):
            raise AssertionError("weekend: nothing should be fetched")

    df = build_panel(NoCalls(), NoCalls(), None, date(2026, 11, 28), date(2026, 11, 29))
    assert df.empty and "close" in df.columns
