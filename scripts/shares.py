"""Use official FY2027 diluted weighted-average shares from SEC filings.

Only FY2027 10-Q quarterly or 10-K annual facts are accepted. Older
financial-year values and market-cap/price estimates are deliberately ignored.
Missing FY2027 facts remain blank. SEC lookup failures never fail the build.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import date
from typing import Any

SHARES, CIK = 9, 12
FY = 2027
FACT = "WeightedAverageNumberOfDilutedSharesOutstanding"
SEC_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
USER_AGENT = "SP500Ranker/1.0 (contact: shreyesdasi@gmail.com)"
MIN_M, MAX_M = 5.0, 30000.0


def _quarter_or_year_fact(facts: dict[str, Any]) -> tuple[float, str] | None:
    """Return latest FY2027 quarterly/annual diluted share fact, in shares."""
    usgaap = facts.get("facts", {}).get("us-gaap", {})
    concept = usgaap.get(FACT, {})
    candidates: list[tuple[str, str, float]] = []
    for unit, entries in concept.get("units", {}).items():
        if unit.lower() != "shares":
            continue
        for item in entries:
            if item.get("fy") != FY or item.get("form") not in ("10-Q", "10-K"):
                continue
            if item.get("fp") not in ("Q1", "Q2", "Q3", "FY"):
                continue
            try:
                value = float(item["val"])
                end = item["end"]
                filed = item["filed"]
                if value <= 0 or date.fromisoformat(filed) > date.today():
                    continue
                start = item.get("start")
                duration = (date.fromisoformat(end) - date.fromisoformat(start)).days if start else 0
            except (KeyError, TypeError, ValueError):
                continue
            # Standalone quarter in 10-Q, or full fiscal year in 10-K.
            if item["form"] == "10-Q" and not 70 <= duration <= 110:
                continue
            if item["form"] == "10-K" and not 330 <= duration <= 400:
                continue
            candidates.append((end, filed, value))
    if not candidates:
        return None
    end, filed, value = max(candidates, key=lambda x: (x[0], x[1]))
    return value, f"FY{FY} filed {filed}, period ended {end}"


def _sec_diluted_shares(cik: str) -> tuple[float, str] | None:
    url = SEC_URL.format(cik=cik)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip, deflate"})
    with urllib.request.urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return _quarter_or_year_fact(payload)


def fill_missing_shares(rows, prices=None):
    """Replace all legacy share counts with FY2027 SEC diluted counts only.

    The prices argument remains accepted for compatibility with build.py but is
    intentionally unused. This routine catches per-company and outer failures.
    """
    filled: list[tuple[str, float, str]] = []
    missing: list[tuple[str, str]] = []
    # Clear every pre-FY27 value first: no older dataset or Yahoo estimate survives.
    for row in rows:
        if len(row) > SHARES:
            row[SHARES] = None

    for row in rows:
        sym = str(row[0])
        raw_cik = str(row[CIK] or "") if len(row) > CIK else ""
        cik = re.sub(r"\D", "", raw_cik).zfill(10) if raw_cik else ""
        if not cik or cik == "0000000000":
            missing.append((sym, "no SEC CIK in source data"))
            continue
        try:
            result = _sec_diluted_shares(cik)
            if result is None:
                missing.append((sym, "no FY2027 diluted weighted-average shares in SEC company facts"))
            else:
                shares, source = result
                shares_m = shares / 1_000_000
                if MIN_M <= shares_m <= MAX_M:
                    row[SHARES] = round(shares_m, 1)
                    filled.append((sym, row[SHARES], source))
                else:
                    missing.append((sym, f"FY2027 SEC value outside plausibility range: {shares_m:.1f}M"))
        except Exception as exc:
            missing.append((sym, f"SEC lookup failed: {type(exc).__name__}: {exc}"))
        time.sleep(0.12)

    print(f"Filled share counts for {len(filled)} companies: {filled}")
    print(f"No FY2027 official diluted share count for {len(missing)} companies: {missing}")
    return rows
