"""SEC EDGAR TTM fundamentals with reproducible field-level audit trail."""
from __future__ import annotations
import csv, datetime as dt, json, os, re, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CACHE = DATA / "sec_cache"
CONSTITUENTS = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
FACT_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{}.json"
TODAY = dt.date.today()
FLOW_TAGS = {
 "revenue": ["Revenues","RevenueFromContractWithCustomerExcludingAssessedTax","SalesRevenueNet"],
 "operatingIncome": ["OperatingIncomeLoss"],
 "netIncome": ["NetIncomeLoss","ProfitLoss"],
 "operatingCashFlow": ["NetCashProvidedByUsedInOperatingActivities"],
 "epsDiluted": ["EarningsPerShareDiluted"],
}
INSTANT_TAGS = {"totalAssets":["Assets"],"stockholdersEquity":["StockholdersEquity"]}
BANK_SECTORS = ("Bank","Insurance","Brokerage","Capital Markets","Custody","Asset Management")
FINANCIAL_REVENUE_TAGS = ("InterestAndDividendIncomeOperating","NoninterestIncome")
FIELDS = ["revenue","operatingIncome","netIncome","totalAssets","stockholdersEquity","operatingCashFlow","shares","epsDiluted"]
SYMBOL_PREF = {"GOOGL":0,"GOOG":1,"FOXA":0,"FOX":1,"NWSA":0,"NWS":1}

def _get(url, ua, retries=5):
    err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent":ua,"Accept":"application/json"})
            with urllib.request.urlopen(req, timeout=45) as r:
                return r.read()
        except Exception as e:
            err=e
            time.sleep(min(30, 2**attempt))
    raise RuntimeError(f"GET failed after {retries} attempts: {url}: {err}")

def _json_cache(cik, ua):
    CACHE.mkdir(parents=True, exist_ok=True)
    p=CACHE/f"CIK{cik}.json"
    if p.exists():
        try: return json.loads(p.read_text(encoding="utf-8"))
        except Exception: p.unlink(missing_ok=True)
    raw=_get(FACT_URL.format(cik),ua)
    tmp=p.with_suffix(".tmp"); tmp.write_bytes(raw); tmp.replace(p)
    time.sleep(0.27)  # at most 3.7 SEC requests/second
    return json.loads(raw)

def _constituents(ua):
    p=CACHE/"constituents.csv"
    if not p.exists(): p.write_bytes(_get(CONSTITUENTS,ua))
    with p.open(encoding="utf-8-sig",newline="") as f: return list(csv.DictReader(f))

def _d(s):
    try: return dt.date.fromisoformat(s)
    except Exception: return None

def _days(x):
    return ( _d(x.get("end","")) - _d(x.get("start","")) ).days if _d(x.get("end","")) and _d(x.get("start","")) else None

def _facts(payload, tag, taxonomy="us-gaap"):
    return payload.get("facts",{}).get(taxonomy,{}).get(tag,{}).get("units",{})

def _entries(payload, tag, unit=None, taxonomy="us-gaap"):
    out=[]
    for u, arr in _facts(payload,tag,taxonomy).items():
        if unit and u.lower()!=unit.lower(): continue
        for x in arr:
            if x.get("form") not in ("10-K","10-Q") or not x.get("filed") or not x.get("end"): continue
            try: x=dict(x); x["_value"]=float(x["val"]); x["_unit"]=u; out.append(x)
            except Exception: pass
    return out

def _latest_filing(payload):
    filings=[]
    for x in payload.get("filings",{}).get("recent",{}).get("form",[]):
        pass
    # CompanyFacts tags are more reliable for field-level accession selection;
    # use submissions recent only when supplied separately by the facts endpoint.
    dates=[]
    for taxonomy in payload.get("facts",{}).values():
        for concept in taxonomy.values():
            for arr in concept.get("units",{}).values():
                for x in arr:
                    if x.get("form") in ("10-K","10-Q") and x.get("filed") and x.get("end"):
                        dates.append((x["filed"],x["form"],x["end"]))
    return max(dates) if dates else (None,None,None)

def _period_meta(x):
    return {"start":x.get("start",""),"end":x.get("end",""),"form":x.get("form",""),
            "accession":x.get("accn",""),"filed":x.get("filed","")}

def _annual(entries):
    xs=[x for x in entries if x.get("form")=="10-K" and 330<=(_days(x) or 0)<=400]
    return max(xs,key=lambda x:(x["end"],x["filed"])) if xs else None

def _ytd(entries, annual):
    if not annual: return None
    xs=[x for x in entries if x.get("form")=="10-Q" and x.get("start") and x["start"]>annual["end"] and 70<=(_days(x) or 0)<=310]
    return max(xs,key=lambda x:(x["end"],x["filed"])) if xs else None

def _prior_ytd(entries, current):
    if not current: return None
    days=_days(current)
    xs=[x for x in entries if x.get("form")=="10-Q" and x.get("start") and 70<=(_days(x) or 0)<=310
        and abs((_days(x) or 0)-days)<=7
        and x["end"]<current["end"] and 330<=((_d(current["end"])-_d(x["end"])).days)<=400]
    return max(xs,key=lambda x:(x["end"],x["filed"])) if xs else None

def _select_flow(payload, field, sector):
    flags=[]
    tags=FLOW_TAGS[field]
    if field=="operatingCashFlow" and any(k.lower() in sector.lower() for k in BANK_SECTORS):
        return None, None, None, ["cash flow excluded for financial-sector business model"]
    chosen=None; tag=None
    available=[]
    for priority,candidate in enumerate(tags):
        entries=_entries(payload,candidate,None if field=="epsDiluted" else "USD")
        if entries:
            latest=max(entries,key=lambda x:(x.get("filed",""),x.get("end","")))
            available.append((priority,latest.get("filed",""),latest.get("end",""),candidate,entries))
    if available:
        if field=="netIncome":
            # NetIncomeLoss is mandatory first choice; ProfitLoss is fallback only.
            _,_,_,tag,chosen=min(available,key=lambda z:z[0])
        else:
            _,_,_,tag,chosen=max(available,key=lambda z:(z[1],z[2],-z[0]))
    if field=="revenue" and not chosen and "Financials" in sector:
        a=_entries(payload,FINANCIAL_REVENUE_TAGS[0],"USD")
        b=_entries(payload,FINANCIAL_REVENUE_TAGS[1],"USD")
        if a and b:
            # The two concepts must refer to the same accession and period.
            amap={(x.get("accn"),x.get("start"),x.get("end")):x for x in a}
            bmap={(x.get("accn"),x.get("start"),x.get("end")):x for x in b}
            keys=sorted(set(amap)&set(bmap),key=lambda k:(k[2],amap[k].get("filed","")))
            if keys:
                k=keys[-1]; x=dict(amap[k]); x["_value"]=amap[k]["_value"]+bmap[k]["_value"]
                chosen=[x]; tag=FINANCIAL_REVENUE_TAGS[0]+" + "+FINANCIAL_REVENUE_TAGS[1]
    if not chosen: return None,None,None,["not reported in SEC company facts"]
    if field=="netIncome" and tag=="ProfitLoss": flags.append("used ProfitLoss fallback; NetIncomeLoss unavailable")
    annual=_annual(chosen)
    ytd=_ytd(chosen,annual)
    prior=_prior_ytd(chosen,ytd)
    global_latest=_latest_filing(payload)
    latest_q=bool(annual and global_latest[1]=="10-Q" and global_latest[2]>annual.get("end",""))
    if ytd:
        if prior:
            value=annual["_value"]+ytd["_value"]-prior["_value"]
            method="TTM"
            meta=ytd
        else:
            return None,tag,None,["YTD fact found but matching prior-year YTD unavailable; not substituting annual"]
    elif latest_q:
        return None,tag,None,["latest 10-Q exists but a usable YTD fact is not reported; not substituting older annual"]
    elif annual:
        value=annual["_value"]; method="annual"; meta=annual
    else:
        # Latest duration fact is used only when it is a complete annual period.
        return None,tag,None,["no complete annual fact or matched current/prior YTD pair"]
    if field=="epsDiluted":
        pass
    audit={"tag":tag,"method":method,"meta":_period_meta(meta),"annual":annual,"ytd":ytd,"prior":prior,"value":value}
    # Independent check: sum the four latest discrete quarter facts when present.
    q=[x for x in chosen if x.get("start") and 70<=(_days(x) or 0)<=110]
    q.sort(key=lambda x:(x["end"],x["filed"]))
    quarters=[]
    for x in q:
        if not quarters or x["end"]!=quarters[-1]["end"]: quarters.append(x)
    if len(quarters)>=4:
        qsum=sum(x["_value"] for x in quarters[-4:])
        audit["qsum"]=qsum
        if value and abs(qsum-value)/max(abs(value),1e-9)>.01: flags.append(f"four-quarter sum differs by {abs(qsum-value)/abs(value):.1%}")
    else:
        if annual and ytd and prior:
            audit["qsum"]=annual["_value"]+ytd["_value"]-prior["_value"]
            audit["qsum_method"]="cumulative YTD bridge (not an independent check)"
            flags.append("discrete four-quarter facts unavailable; four-quarter bridge shown, not an independent check")
        else:
            audit["qsum"]=None
            flags.append("discrete four-quarter facts unavailable; no valid cumulative bridge")
    return value,audit,tag,flags

def _instant(payload, tag):
    xs=[]
    for unit,arr in _facts(payload,tag).items():
        for x in arr:
            if x.get("form") in ("10-K","10-Q") and x.get("end") and x.get("filed") and "start" not in x:
                try: y=dict(x); y["_value"]=float(x["val"]); xs.append(y)
                except Exception: pass
    return max(xs,key=lambda x:(x["end"],x["filed"])) if xs else None

def _shares(payload):
    flags=[]
    xs=_entries(payload,"EntityCommonStockSharesOutstanding",None,"dei")
    if xs:
        latest=max(xs,key=lambda x:(x["end"],x["filed"]))
        same=[x for x in xs if x["end"]==latest["end"] and x["filed"]==latest["filed"]]
        # Multiple cover-page facts at same date are a class-review signal.
        val=sum(x["_value"] for x in same)
        if len(same)>1: flags.append("multiple same-period cover-page share facts; summed, review share classes")
        return val,{"tag":"dei:EntityCommonStockSharesOutstanding","method":"latest instant","meta":_period_meta(latest)},flags
    # Explicit fallback: latest diluted weighted-average shares, marked as such.
    candidates=_entries(payload,"WeightedAverageNumberOfDilutedSharesOutstanding","shares")
    if candidates:
        x=max(candidates,key=lambda z:(z["end"],z["filed"]))
        flags.append("cover-page current shares missing; diluted weighted-average shares fallback")
        return x["_value"],{"tag":"us-gaap:WeightedAverageNumberOfDilutedSharesOutstanding","method":"latest instant fallback","meta":_period_meta(x)},flags
    return None,None,["current shares and diluted weighted-average fallback not reported"]

def _fmt(v, scale=True):
    if v is None: return None
    return round(v/1_000_000,1) if scale else round(v,2)

def _audit_row(sym,field,value,source,flags):
    m=(source or {}).get("meta",{})
    return {"symbol":sym,"field":field,"value":value,"tag":(source or {}).get("tag",""),
      "period_start":m.get("start",""),"period_end":m.get("end",""),"form":m.get("form",""),
      "accession_number":m.get("accession",""),"filed_date":m.get("filed",""),
      "method":(source or {}).get("method",""),"flags":"; ".join(flags)}

def _pctdiff(a,b):
    if a is None or b is None: return None
    if abs(b)<1e-12: return 0 if abs(a)<1e-12 else float("inf")
    return abs(a-b)/abs(b)

def build_ttm_report(prices, published_rows):
    ua=os.environ.get("SEC_USER_AGENT","").strip()
    if not ua: raise RuntimeError("SEC_USER_AGENT GitHub secret/environment variable is required")
    constituents=_constituents(ua)
    if not 480 <= len(constituents) <= 520:
        raise RuntimeError(f"Expected 480–520 constituent rows before CIK dedupe; got {len(constituents)}")
    # Keep class A where CIKs are shared; do not duplicate a registrant.
    bycik={}
    for c in constituents:
        cik=re.sub(r"\D","",c.get("CIK","")).zfill(10)
        if not cik or cik=="0000000000": continue
        sym=c.get("Symbol","").replace("-",".")
        if cik not in bycik or SYMBOL_PREF.get(sym,5)<SYMBOL_PREF.get(bycik[cik].get("Symbol","").replace("-","."),5):
            bycik[cik]=c
    if not 495 <= len(bycik) <= 505:
        raise RuntimeError(f"Expected about 495–505 companies after CIK dedupe; got {len(bycik)}")
    published={r[0]:r for r in published_rows}
    out=[]; audits=[]; comp=[]; computations={}; missing={}; counts={"TTM":0,"annual":0}
    flags_count={"stale":0,"multi":0,"share_outlier":0,"crosscheck":0,"eps_split":0}
    counts["ttm_companies"]=0; counts["annual_only_companies"]=0
    for n,(cik,c) in enumerate(sorted(bycik.items(),key=lambda z:z[1].get("Symbol",""))):
        sym=c["Symbol"].replace("-","."); sector=c.get("GICS Sector","")
        business_type=sector+" "+c.get("GICS Sub-Industry","")
        try: payload=_json_cache(cik,ua)
        except Exception as e:
            why=f"SEC Company Facts request failed: {type(e).__name__}: {e}"
            missing[sym]=[why]
            nullrow=[sym,c.get("Security",""),sector,None,None,None,None,None,None,None,None,None,cik]
            out.append(nullrow)
            for field in FIELDS: audits.append(_audit_row(sym,field,None,None,[why]))
            continue
        vals={}; sources={}; company_flags=[]; company_methods=[]
        for field in ("revenue","operatingIncome","netIncome","operatingCashFlow","epsDiluted"):
            value,source,tag,fl=_select_flow(payload,field,business_type)
            vals[field]=_fmt(value,field!="epsDiluted")
            sources[field]=source
            company_flags.extend(f"{field}: {x}" for x in fl)
        for field, tags in INSTANT_TAGS.items():
            x=_instant(payload,tags[0])
            vals[field]=_fmt(x["_value"]) if x else None
            sources[field]={"tag":"us-gaap:"+tags[0],"method":"latest instant","meta":_period_meta(x)} if x else None
            if not x: company_flags.append(f"{field}: not reported")
        sh,shsrc,shflags=_shares(payload)
        vals["shares"]=_fmt(sh)
        sources["shares"]=shsrc
        company_flags.extend("shares: "+x for x in shflags)
        # Determine dataThrough from most recent reported balance sheet.
        inst_dates=[sources[k]["meta"]["end"] for k in INSTANT_TAGS if sources.get(k)]
        through=max(inst_dates) if inst_dates else None
        stale=bool(through and (_d(through) is not None) and (_d(through)<TODAY-dt.timedelta(days=456)))
        if stale: company_flags.append("stale: balance-sheet date older than 15 months"); flags_count["stale"]+=1
        if any("multiple same-period" in x for x in shflags): flags_count["multi"]+=1
        # Cross-check cover shares against yfinance market cap when available.
        # yfinance market cap is optional; prices.py remains unchanged.
        try:
            import yfinance as yf
            fi=yf.Ticker(sym.replace(".","-")).fast_info
            mc=fi.get("market_cap") if hasattr(fi,"get") else None
            px=prices.get(sym)
            if mc and px and sh:
                implied=float(mc)/float(px)/1_000_000
                if _pctdiff(vals["shares"],implied)>.15:
                    company_flags.append(f"share-count outlier: SEC {vals['shares']:.1f}M vs yfinance market-cap/price {implied:.1f}M")
                    flags_count["share_outlier"]+=1
        except Exception: pass
        for field in FIELDS:
            src=sources.get(field); flags=[x for x in company_flags if x.startswith(field+":")]
            audits.append(_audit_row(sym,field,vals.get(field),src,flags))
        # Cross-check EPS x current shares against net income.
        if vals["epsDiluted"] is not None and vals["shares"] is not None and vals["netIncome"] is not None:
            product=vals["epsDiluted"]*vals["shares"]
            if _pctdiff(product,vals["netIncome"])>.15:
                company_flags.append("EPS x current shares differs from net income by >15%; possible split/weighted-average mismatch")
                flags_count["eps_split"]+=1
        # Include company-level flags in audit rows for transparency.
        for a in audits[-len(FIELDS):]:
            a["flags"]="; ".join(filter(None,[a["flags"],*company_flags]))
        # Revenue tag, net-income fallback and quarter cross-checks are visible in report.
        for field in ("revenue","operatingIncome","netIncome","operatingCashFlow","epsDiluted"):
            src=sources.get(field)
            if src and src.get("method")=="TTM": counts["TTM"]+=1; company_methods.append("TTM")
            elif src and src.get("method")=="annual": counts["annual"]+=1; company_methods.append("annual")
            if src and src.get("qsum") is not None and vals[field] is not None:
                if _pctdiff(src["qsum"],(src["value"] or 0))>.01:
                    flags_count["crosscheck"]+=1
        row=[sym,c.get("Security",""),sector,vals["revenue"],vals["operatingIncome"],vals["netIncome"],
             vals["totalAssets"],vals["stockholdersEquity"],vals["operatingCashFlow"],vals["shares"],
             vals["epsDiluted"],through,cik]
        out.append(row)
        if "TTM" in company_methods: counts["ttm_companies"]+=1
        elif "annual" in company_methods: counts["annual_only_companies"]+=1
        if any(vals.get(k) is None for k in FIELDS):
            missing[sym]=[f for f in company_flags if any(k+":" in f for k in FIELDS)]
        if sym in ("AAPL","MSFT","NVDA","WMT","JPM","KO","META","AMZN","XOM","LITE"):
            computations[sym]={}
            for field in ("revenue","operatingIncome","netIncome","operatingCashFlow","epsDiluted"):
                src=sources.get(field) or {}
                def v(x): return _fmt(x,field!="epsDiluted") if x is not None else None
                computations[sym][field]={"annual":v(src.get("annual",{}).get("_value")) if src.get("annual") else None,
                    "current_ytd":v(src.get("ytd",{}).get("_value")) if src.get("ytd") else None,
                    "prior_ytd":v(src.get("prior",{}).get("_value")) if src.get("prior") else None,
                    "ttm":vals[field],"four_quarter_sum":v(src.get("qsum")),"tag":src.get("tag"),
                    "method":src.get("method"),"flags":[x for x in company_flags if field+":" in x]}
    out.sort(key=lambda r:r[0])
    # CSV audit, deterministic ordering.
    DATA.mkdir(parents=True,exist_ok=True)
    with (DATA/"audit.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=["symbol","field","value","tag","period_start","period_end","form","accession_number","filed_date","method","flags"])
        w.writeheader(); w.writerows(audits)
    (DATA/"ttm_rows.json").write_text(json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    old={r[0]:r for r in published_rows}
    diffs=[]
    for r in out:
        p=old.get(r[0])
        if not p: continue
        for field,col in (("revenue",3),("netIncome",5),("totalAssets",6),("stockholdersEquity",7),("shares",9)):
            a,b=r[col],p[col]
            d=_pctdiff(a,b)
            if d is not None and d>.05:
                audit=next((x for x in audits if x["symbol"]==r[0] and x["field"]==field),{})
                reason=f"new SEC period/tag {audit.get('period_end','')} {audit.get('tag','')}; {audit.get('flags','')}"
                diffs.append((r[0],field,b,a,d,reason))
    diffs.sort(key=lambda x:x[4],reverse=True)
    ni=[]
    for r in out:
        p=old.get(r[0])
        if p and r[5] is not None and p[5] is not None:
            ni.append((r[0],p[5],r[5],r[5]-p[5],_pctdiff(r[5],p[5]) or 0))
    ni.sort(key=lambda x:abs(x[3]),reverse=True)
    miss_counts={k:sum(1 for r in out if r[{"revenue":3,"netIncome":5,"totalAssets":6,"stockholdersEquity":7,"shares":9}[k]] is None) for k in ("revenue","netIncome","totalAssets","stockholdersEquity","shares")}
    stale_syms=[r[0] for r in out if r[11] and _d(r[11]) and _d(r[11])<TODAY-dt.timedelta(days=456)]
    lines=["# SEC TTM Phase 1 reconciliation","",f"Generated {TODAY.isoformat()}. No page publishing unless PUBLISH_TTM=true.","",
      f"Companies after CIK deduplication: **{len(out)}**. Companies with at least one TTM field: **{counts['ttm_companies']}**; annual-only companies: **{counts['annual_only_companies']}**. TTM field results: **{counts['TTM']}**; annual field results: **{counts['annual']}**.",
      f"Stale balance sheets (>15 months): **{len(stale_syms)}**. Multi-class share flags: **{flags_count['multi']}**. Share-count outliers: **{flags_count['share_outlier']}**. Four-quarter cross-check failures (>1%): **{flags_count['crosscheck']}**.","",
      "## Coverage / missing values","", "| Field | Missing | Coverage |","|---|---:|---:|"]
    for k,n in miss_counts.items(): lines.append(f"| {k} | {n} | {100*(len(out)-n)/max(len(out),1):.1f}% |")
    lines+=["","### Companies with missing required fields",""]
    for s,why in sorted(missing.items()): lines.append(f"- **{s}:** {'; '.join(why) or 'SEC facts unavailable'}")
    lines+=["","## All >5% differences vs currently published fundamentals","",
      "| Symbol | Field | Published ($M/sh) | SEC TTM ($M/sh) | Change | Reason |","|---|---|---:|---:|---:|---|"]
    for s,k,b,a,d,why in diffs: lines.append(f"| {s} | {k} | {b} | {a} | {d:.1%} | {why.replace('|','/')} |")
    lines+=["","## Top 20 absolute net-income changes vs published page","","| Symbol | Published NI ($M) | SEC TTM NI ($M) | Change ($M) | Change % |","|---|---:|---:|---:|---:|"]
    for s,b,a,delta,pct in ni[:20]: lines.append(f"| {s} | {b} | {a} | {delta:.1f} | {pct:.1%} |")
    lines+=["","## Ten-company computation checks",""]
    for s,vals in computations.items():
        lines += [f"### {s}","", "| Field | Annual | Current YTD | Prior YTD | TTM | 4-quarter sum | Tag |","|---|---:|---:|---:|---:|---:|---|"]
        for k,v in vals.items(): lines.append(f"| {k} | {v['annual']} | {v['current_ytd']} | {v['prior_ytd']} | {v['ttm']} | {v['four_quarter_sum']} | {v['tag']} |")
        lines.append("")
    (DATA/"reconciliation.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    report=(f"SEC TTM Phase 1: {len(out)} companies after CIK dedupe; TTM field results {counts['TTM']}; "
      f"annual-only field results {counts['annual']}; stale {len(stale_syms)}; multi-class flags {flags_count['multi']}; "
      f"share outliers {flags_count['share_outlier']}; cross-check failures {flags_count['crosscheck']}; "
      f"missing required fields {miss_counts}. Artifacts: data/ttm_rows.json, data/audit.csv, data/reconciliation.md")
    print(report)
    return out,report
