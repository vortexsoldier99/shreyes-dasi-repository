"""Fill in missing share counts using Yahoo market cap / price.

Only touches rows where the page cannot already infer shares itself
(no reported diluted shares AND no usable net income + EPS pair).
Never raises: a failure just leaves the row as it was.
"""
import time

import yfinance as yf

SHARES, NI, EPS, SYM = 9, 5, 10, 0     # column positions in the data rows
MIN_M, MAX_M = 5, 30000                # plausible share count range, in millions


def to_yahoo(sym):
    return sym.replace(".", "-")


def page_can_infer(row):
    eps, ni = row[EPS], row[NI]
    return bool(eps and ni is not None and abs(eps) > 0.05 and ni * eps > 0)


def _market_cap(sym):
    t = yf.Ticker(to_yahoo(sym))
    try:
        fi = t.fast_info
        for key in ("marketCap", "market_cap"):
            try:
                v = fi[key]
            except Exception:
                v = None
            if v:
                return float(v)
    except Exception:
        pass
    try:
        v = t.info.get("marketCap")
        if v:
            return float(v)
    except Exception:
        pass
    return None


def fill_missing_shares(rows, prices):
    filled = []
    for row in rows:
        sym = row[SYM]
        if row[SHARES] is not None or page_can_infer(row):
            continue
        px = prices.get(sym)
        if not px:
            continue
        try:
            mc = _market_cap(sym)
            if not mc:
                continue
            shares_m = mc / px / 1e6
            if MIN_M <= shares_m <= MAX_M:
                row[SHARES] = round(shares_m, 1)
                filled.append((sym, row[SHARES]))
        except Exception as exc:
            print(f"  shares for {sym} failed: {exc}")
        time.sleep(0.5)
    print(f"Filled share counts for {len(filled)} companies: {filled}")
    return rows
