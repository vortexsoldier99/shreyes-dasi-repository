#!/usr/bin/env python3
"""Build the static S&P 500 ranker from datasets CSVs and daily Yahoo closes."""
from __future__ import annotations
import csv, datetime as dt, json, math, os, re, sys, tempfile, urllib.request
from pathlib import Path
from typing import Any
from prices import fetch_prices
from sec_ttm import build_ttm_report

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE, OUTPUT = ROOT / "src/template.html", ROOT / "index.html"
FINANCIALS_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies-financials/main/data/constituents-financials.csv"
CONSTITUENTS_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
NUMERIC_FIELDS = set(range(3, 11))

def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "SP500Ranker/1.0 (contact: shreyesdasi@gmail.com)"})
    with urllib.request.urlopen(req, timeout=45) as response:
        return response.read().decode("utf-8-sig")

def read_csv(url: str) -> list[dict[str, str]]:
    return list(csv.DictReader(fetch_text(url).splitlines()))

def symbol_key(symbol: str) -> str:
    return (symbol or "").strip().upper().replace("-", ".")

def number(value: Any, millions: bool = False) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        value = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return round(value / 1_000_000, 1) if millions else value

def make_fundamentals() -> tuple[list[list[Any]], str]:
    constituents, financials = read_csv(CONSTITUENTS_URL), read_csv(FINANCIALS_URL)
    if not constituents or not financials:
        raise RuntimeError("One or both source CSVs were empty.")
    current = {symbol_key(r.get("Symbol", "")): r for r in constituents if r.get("Symbol")}
    financial_by_symbol = {symbol_key(r.get("Symbol", "")): r for r in financials if r.get("Symbol")}
    rows = []
    for key, constituent in current.items():
        source = financial_by_symbol.get(key)
        if not source:
            continue
        revenue, net_income = number(source.get("Revenue"), True), number(source.get("Net Income"), True)
        if revenue is None and net_income is None:
            continue
        cik_raw = re.sub(r"\D", "", source.get("CIK", ""))
        cik = cik_raw.zfill(10) if cik_raw else None
        fye = (source.get("Fiscal Year End") or "").strip() or None
        if fye and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fye):
            fye = None
        rows.append([
            (constituent.get("Symbol") or source.get("Symbol") or "").strip().replace("-", "."),
            (constituent.get("Security") or source.get("Name") or "").strip(),
            (constituent.get("GICS Sector") or source.get("Sector") or "").strip(),
            revenue,
            number(source.get("Operating Income"), True),
            net_income,
            number(source.get("Total Assets"), True),
            number(source.get("Stockholders Equity"), True),
            number(source.get("Operating Cash Flow"), True),
            number(source.get("Diluted Shares"), True),
            number(source.get("EPS Diluted")),
            fye, cik
        ])
    rows.sort(key=lambda r: r[0])
    validate(rows)
    dates = [r[11] for r in rows if r[11]]
    return rows, max(dates) if dates else dt.date.today().isoformat()

def validate(rows: list[list[Any]]) -> None:
    if not 480 <= len(rows) <= 520:
        raise ValueError(f"Expected 480–520 companies after filtering; got {len(rows)}.")
    seen = set()
    for i, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 13:
            raise ValueError(f"Row {i} does not contain exactly 13 fields.")
        if not isinstance(row[0], str) or not row[0] or row[0] in seen:
            raise ValueError(f"Missing or duplicate symbol in row {i}: {row[0]!r}")
        seen.add(row[0])
        if not isinstance(row[1], str) or not isinstance(row[2], str):
            raise ValueError(f"Invalid name or sector for {row[0]}.")
        for col in NUMERIC_FIELDS:
            value = row[col]
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError(f"Invalid numeric field {col} for {row[0]}.")
        if row[11] is not None and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row[11]):
            raise ValueError(f"Invalid fiscal year-end for {row[0]}.")
        if row[12] is not None and not re.fullmatch(r"\d{10}", row[12]):
            raise ValueError(f"Invalid CIK for {row[0]}.")

def render(rows: list[list[Any]], snapshot_date: str, prices: dict[str, Any]) -> None:
    template = TEMPLATE.read_text(encoding="utf-8")
    markers = ("__DATA__", "__PRICES__", "__DATE__")
    for marker in markers:
        if template.count(marker) != 1:
            raise ValueError(f"Template must contain exactly one {marker}.")
    data_json = json.dumps(rows, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    price_json = json.dumps(prices, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = template.replace("__DATA__", data_json).replace("__PRICES__", price_json).replace("__DATE__", snapshot_date)
    data_match = re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S)
    price_match = re.search(r'<script id="prices" type="application/json">(.*?)</script>', html, re.S)
    if not data_match or not price_match:
        raise ValueError("Generated HTML is missing embedded JSON blocks.")
    json.loads(data_match.group(1).replace("<\\/", "</"))
    json.loads(price_match.group(1).replace("<\\/", "</"))
    if any(m in html for m in markers):
        raise ValueError("Unfilled template placeholder remains.")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=OUTPUT.parent, delete=False) as f:
        f.write(html)
        temp = f.name
    os.replace(temp, OUTPUT)

def main() -> int:
    rows, snapshot = make_fundamentals()
    price_data = fetch_prices([r[0] for r in rows])
    # Phase 1 is report-only by default. SEC TTM data and its audit trail are
    # generated alongside the existing page; publishing remains opt-in.
    publish_ttm = os.environ.get("PUBLISH_TTM", "false").strip().lower() in {"1", "true", "yes"}
    try:
        ttm_rows, report = build_ttm_report(price_data["prices"], rows)
        print(report)
        if publish_ttm:
            rows = ttm_rows
            validate(rows)
            snapshot = max((r[11] for r in rows if r[11]), default=snapshot)
        else:
            print("PUBLISH_TTM is false: keeping the existing CSV fundamentals in index.html.")
    except Exception as exc:
        if publish_ttm:
            raise
        print(f"SEC TTM report generation failed; existing page remains unchanged: {type(exc).__name__}: {exc}", file=sys.stderr)
    render(rows, snapshot, price_data)
    print(f"Built {OUTPUT}: {len(rows)} companies, {len(price_data['prices'])} prices as of {price_data['asof']}; fundamentals snapshot {snapshot}.")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"BUILD FAILED: {exc}", file=sys.stderr)
        raise SystemExit(1)
