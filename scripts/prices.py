"""Fetch latest daily closes for S&P 500 symbols with yfinance.

Returns {"asof": "YYYY-MM-DD", "prices": {"AAPL": 190.25, ...}} keyed by the
index's own symbols (BRK.B, not BRK-B). Raises RuntimeError if coverage is poor.
"""
import math
import time
import datetime as dt

import pandas as pd
import yfinance as yf

CHUNK = 100          # tickers per request
RETRIES = 3
MIN_COVERAGE = 0.90  # fail the build below this share of symbols
MAX_STALE_DAYS = 4   # drop tickers whose last close is older than the newest by more than this


def to_yahoo(sym: str) -> str:
    return sym.replace(".", "-")


def _download(tickers):
    for attempt in range(RETRIES):
        try:
            df = yf.download(
                tickers, period="5d", interval="1d", group_by="ticker",
                auto_adjust=False, progress=False, threads=True,
            )
            if df is not None and not df.empty:
                return df
        except Exception as exc:  # network, rate limit, parse errors
            print(f"  attempt {attempt + 1} failed: {exc}")
        time.sleep(2 * 2 ** attempt)
    return None


def _last_close(df, ticker):
    try:
        close = df[ticker]["Close"] if isinstance(df.columns, pd.MultiIndex) else df["Close"]
    except KeyError:
        return None
    close = close.dropna()
    if close.empty:
        return None
    px = float(close.iloc[-1])
    if not math.isfinite(px) or px <= 0:
        return None
    return px, close.index[-1].date()


def fetch_prices(symbols, chunk=CHUNK):
    found = {}  # symbol -> (price, date)
    for i in range(0, len(symbols), chunk):
        part = symbols[i:i + chunk]
        back = {to_yahoo(s): s for s in part}
        print(f"Prices {i + 1}-{i + len(part)} of {len(symbols)}")
        df = _download(list(back))
        if df is None:
            continue
        for y, s in back.items():
            got = _last_close(df, y)
            if got:
                found[s] = got
        time.sleep(1)  # be polite between chunks

    if not found:
        raise RuntimeError("No prices fetched")
    newest = max(d for _, d in found.values())
    keep = {s: round(px, 2) for s, (px, d) in found.items()
            if (newest - d).days <= MAX_STALE_DAYS}
    coverage = len(keep) / len(symbols)
    print(f"Prices for {len(keep)} of {len(symbols)} symbols ({coverage:.0%}), as of {newest}")
    if coverage < MIN_COVERAGE:
        raise RuntimeError(f"Only {coverage:.0%} price coverage, refusing to publish")
    return {"asof": newest.isoformat(), "prices": dict(sorted(keep.items()))}
