"""Render src/template.html into index.html, safely.

    from render_page import render_page
    html = render_page(template_text, rows, price_data, date_text)

- rows:        list of 13-field company rows (see ROW_SPEC)
- price_data:  {"asof": "YYYY-MM-DD", "prices": {"AAPL": 190.25, ...}}  (or None)
- date_text:   the FUNDAMENTALS snapshot date shown in the footer, e.g. "December 19, 2026"

Raises ValueError / RuntimeError on anything wrong, so a bad build fails the
workflow and the previously published page stays live. Never returns a page
that still contains a placeholder.

CLI (for testing):
    python render_page.py --template src/template.html --rows rows.json \
        --prices prices.json --date "December 19, 2026" --out index.html
"""
import argparse
import html as _html
import json
import math
import re

PLACEHOLDERS = ("__DATA__", "__PRICES__", "__DATE__")
# [symbol, name, sector, revenue, operatingIncome, netIncome, totalAssets,
#  equity, operatingCashFlow, shares, epsDiluted, dataThrough, cik]
N_FIELDS = 13
NUMERIC = range(3, 11)          # fields 3..10 are numbers or None
MIN_ROWS, MAX_ROWS = 450, 530


def _num(v):
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError(f"boolean in numeric field: {v!r}")
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"non-numeric value in numeric field: {v!r}")
    return f if math.isfinite(f) else None      # NaN / inf become null


def clean_rows(rows):
    """Return new rows with numpy/NaN values normalised. Raises on bad structure."""
    out, seen = [], set()
    if not isinstance(rows, (list, tuple)):
        raise ValueError("rows must be a list")
    if not (MIN_ROWS <= len(rows) <= MAX_ROWS):
        raise ValueError(f"unexpected number of companies: {len(rows)}")
    for r in rows:
        r = list(r)
        if len(r) != N_FIELDS:
            raise ValueError(f"row has {len(r)} fields, expected {N_FIELDS}: {r[:2]}")
        sym = r[0]
        if not isinstance(sym, str) or not sym:
            raise ValueError(f"bad symbol: {sym!r}")
        if sym in seen:
            raise ValueError(f"duplicate symbol: {sym}")
        seen.add(sym)
        for i in (1, 2):
            r[i] = "" if r[i] is None else str(r[i])
        for i in NUMERIC:
            r[i] = _num(r[i])
        r[11] = None if r[11] in (None, "") else str(r[11])
        r[12] = str(r[12]).zfill(10)
        out.append(r)
    return out


def clean_prices(price_data):
    if not price_data:
        return {"asof": "", "prices": {}}
    asof = str(price_data.get("asof", ""))
    if asof and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", asof):
        raise ValueError(f"bad prices asof date: {asof!r}")
    prices = {}
    for sym, px in (price_data.get("prices") or {}).items():
        f = _num(px)
        if f is not None and f > 0:
            prices[str(sym)] = round(f, 2)
    return {"asof": asof, "prices": prices}


def _json(obj):
    # compact, valid inside <script>, never closes the tag early
    return json.dumps(obj, separators=(",", ":"), allow_nan=False,
                      ensure_ascii=False).replace("</", "<\\/")


def _block(html, script_id):
    m = re.search(r'<script id="%s" type="application/json">(.*?)</script>' % script_id, html, re.S)
    if not m:
        raise RuntimeError(f'script block "{script_id}" not found in generated page')
    return m.group(1)


def render_page(template_text, rows, price_data, date_text, fill_shares=True):
    for token in PLACEHOLDERS:
        if template_text.count(token) != 1:
            raise RuntimeError(f"template must contain {token} exactly once, found {template_text.count(token)}")

    prices = clean_prices(price_data)
    rows = clean_rows(rows)

    if fill_shares and prices["prices"]:
        try:
            from shares import fill_missing_shares        # needs yfinance; optional
            rows = clean_rows(fill_missing_shares(rows, prices["prices"]))
        except Exception as exc:                          # never fail the build for this
            print(f"WARNING: share-count filling skipped: {exc}")

    html = (template_text
            .replace("__DATA__", _json(rows))
            .replace("__PRICES__", _json(prices))
            .replace("__DATE__", _html.escape(str(date_text))))

    # safety checks: no placeholder left, and both JSON blocks parse back to what we wrote
    for token in PLACEHOLDERS:
        if token in html:
            raise RuntimeError(f"unreplaced placeholder {token} in generated page")
    if json.loads(_block(html, "data")) != json.loads(_json(rows)):
        raise RuntimeError("data block does not round-trip")
    if json.loads(_block(html, "prices")) != json.loads(_json(prices)):
        raise RuntimeError("prices block does not round-trip")
    return html


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", required=True)
    ap.add_argument("--rows", required=True)
    ap.add_argument("--prices", default=None)
    ap.add_argument("--date", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-shares", action="store_true")
    a = ap.parse_args()
    rows = json.load(open(a.rows))
    prices = json.load(open(a.prices)) if a.prices else None
    page = render_page(open(a.template, encoding="utf-8").read(), rows, prices, a.date, fill_shares=not a.no_shares)
    open(a.out, "w", encoding="utf-8").write(page)
    print(f"wrote {a.out} ({len(page):,} bytes, {len(rows)} companies)")
