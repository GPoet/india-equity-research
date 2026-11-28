"""Five years of daily prices for every listed company, from the exchanges' own end-of-day
files (NSE and BSE, both formats each), with split and bonus factors so returns can be
chained honestly. This is the history the gem model learns from and is tested on."""

from __future__ import annotations

import csv
import io
import logging
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from eqr.cache import Cache
from eqr.nse_client import NseClient, NseError, NseNotFound
from eqr.sources.bhavcopy import BhavcopySource
from eqr.sources.bse import BHAV_URL as BSE_UDIFF_URL
from eqr.sources.bse import parse_bse_bhavcopy
from eqr.sources.corporate_actions import fetch_share_factors

log = logging.getLogger(__name__)

BSE_LEGACY_URL = "https://www.bseindia.com/download/BhavCopy/Equity/EQ_ISINCODE_{day:%d%m%y}.zip"
BSE_UDIFF_FROM = date(2024, 7, 8)


def parse_bse_legacy(text: str) -> dict[str, dict[str, Any]]:
    """Old BSE file (EQ_ISINCODE_ddmmyy): equity shares only (type Q, company ISINs INE...)."""
    out: dict[str, dict[str, Any]] = {}
    for r in csv.DictReader(io.StringIO(text)):
        isin = (r.get("ISIN_CODE") or "").strip()
        if (r.get("SC_TYPE") or "").strip() != "Q" or not isin.startswith("INE"):
            continue
        try:
            out[f"BSE:{r['SC_CODE'].strip()}"] = {
                "day": datetime.strptime(r["TRADING_DATE"].strip(), "%d-%b-%y").date(),
                "close": float(r["CLOSE"]),
                "prev": float(r["PREVCLOSE"] or 0),
                "volume": float(r["NO_OF_SHRS"] or 0),
                "turnover": float(r["NET_TURNOV"] or 0),
                "series": (r.get("SC_GROUP") or "").strip(),
                "isin": isin,
            }
        except (KeyError, ValueError):
            continue
    return out


def _bse_text(client: NseClient, cache: Cache, day: date) -> str | None:
    key = f"bsebhav:{day.isoformat()}"
    if (hit := cache.get(key)) is not None:
        return hit
    urls = [BSE_UDIFF_URL.format(day=day), BSE_LEGACY_URL.format(day=day)]
    if day < BSE_UDIFF_FROM:
        urls.reverse()
    for url in urls:
        try:
            raw = client.get_bytes(url)
        except NseNotFound:
            continue
        except NseError as exc:
            log.warning("BSE file %s: %s", day, exc)
            continue
        if raw[:2] == b"PK":
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                text = z.read(z.namelist()[0]).decode("utf-8", "replace")
        else:
            text = raw.decode("utf-8-sig", "replace")
        if text.startswith(("TradDt", "SC_CODE")):  # a real file, not a web page
            cache.set(key, text, ttl=None)
            return text
    return None


def bse_day(client: NseClient, cache: Cache, day: date) -> dict[str, dict[str, Any]]:
    text = _bse_text(client, cache, day)
    if text is None:
        return {}
    if text.startswith("SC_CODE"):
        return parse_bse_legacy(text)
    out = {}
    for code, b in parse_bse_bhavcopy(text).items():
        if b.isin.startswith("INE"):
            out[f"BSE:{code}"] = {
                "day": b.trade_date,
                "close": b.close,
                "prev": b.prev_close,
                "volume": b.volume,
                "turnover": b.turnover,
                "series": b.series,
                "isin": b.isin,
            }
    return out


def nse_day(bhav: BhavcopySource, day: date) -> dict[str, dict[str, Any]]:
    bars = bhav.for_day(day)
    if not bars:
        return {}
    return {
        s: {
            "day": b.trade_date,
            "close": b.close,
            "prev": b.prev_close,
            "volume": b.volume,
            "turnover": b.turnover,
            "series": b.series,
            "isin": b.isin,
        }
        for s, b in bars.items()
    }


def build_panel(
    nse: NseClient, bse: NseClient, cache: Cache, start: date, end: date, progress: bool = False
) -> pd.DataFrame:
    """Long table: day, key, close, prev, volume, turnover, series, isin, exchange."""
    bhav = BhavcopySource(nse, cache)
    rows: list[dict[str, Any]] = []
    d, n = start, 0
    while d <= end:
        if d.weekday() < 5:
            nse_rows = nse_day(bhav, d)
            if nse_rows:  # an NSE trading day; BSE trades the same days
                for k, r in nse_rows.items():
                    rows.append({**r, "key": k, "exchange": "NSE"})
                for k, r in bse_day(bse, cache, d).items():
                    rows.append({**r, "key": k, "exchange": "BSE"})
                n += 1
                if progress and n % 50 == 0:
                    print(f"  {d}: {n} trading days, {len(rows):,} rows", flush=True)
        d += timedelta(days=1)
    columns = ["day", "close", "prev", "volume", "turnover", "series", "isin", "key", "exchange"]
    df = pd.DataFrame(rows, columns=columns)  # no trading days in the range: empty, same columns
    for col in ("close", "prev", "volume", "turnover"):
        df[col] = df[col].astype("float32" if col != "turnover" else "float64")
    for col in ("key", "series", "isin", "exchange"):
        df[col] = df[col].astype("category")
    return df


def nse_factors(client: NseClient, start: date, end: date) -> dict[tuple[str, date], float]:
    """Split/bonus factors for NSE stocks over the whole range, fetched a quarter at a time."""
    out: dict[tuple[str, date], float] = {}
    d = start
    while d <= end:
        stop = min(d + timedelta(days=90), end)
        try:
            out.update(fetch_share_factors(client, d, stop))
        except Exception as exc:  # noqa: BLE001 - a missed chunk shows up as an outlier day
            log.warning("Corporate actions %s..%s unavailable: %s", d, stop, exc)
        d = stop + timedelta(days=1)
    return out


def save(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_pickle(path, compression="xz")


def load(path: Path) -> pd.DataFrame:
    return pd.read_pickle(path, compression="xz")
