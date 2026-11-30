import gc
import json
import os
import threading
import time
import urllib.request
import urllib.error
import urllib.parse
import zipfile
import xml.etree.ElementTree as ET

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(os.path.dirname(BASE_DIR), "data", "acf_cache")
SEED_PATH = os.path.join(BASE_DIR, "workbook_seed.json")
os.makedirs(CACHE_DIR, exist_ok=True)

SEC_HEADERS = {"User-Agent": "ACFStockAnalyzer abdulahadqoziboyev755@gmail.com"}
YF_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}


_FILE_LOCK = threading.Lock()


def _fetch_json(url, headers, cache_name=None, ttl_sec=3600):
    if cache_name:
        cpath = os.path.join(CACHE_DIR, cache_name)
        with _FILE_LOCK:
            if os.path.exists(cpath) and (time.time() - os.path.getmtime(cpath) < ttl_sec):
                try:
                    with open(cpath, "r") as f:
                        return json.load(f)
                except Exception:
                    pass
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if cache_name:
        cpath = os.path.join(CACHE_DIR, cache_name)
        tmp_path = f"{cpath}.{threading.get_ident()}.tmp"
        with _FILE_LOCK:
            with open(tmp_path, "w") as f:
                json.dump(data, f)
            os.replace(tmp_path, cpath)
    return data


def load_workbook_seed():
    if os.path.exists(SEED_PATH):
        with open(SEED_PATH, "r") as f:
            return json.load(f)
    return {}


def get_cik_for_ticker(symbol):
    sym = symbol.strip().upper().replace(".", "-")
    data = _fetch_json(
        "https://www.sec.gov/files/company_tickers.json",
        SEC_HEADERS,
        cache_name="sec_tickers.json",
        ttl_sec=86400 * 7,
    )
    for item in data.values():
        if item.get("ticker", "").upper() == sym:
            return str(item["cik_str"]).zfill(10), item.get("title", sym)
    return None, None


def fetch_yahoo_chart(symbol, range_str="5y", interval="1mo"):
    safe = symbol.replace("^", "CARET_")
    cache_name = f"yf_{safe}_{range_str}_{interval}.json"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range={range_str}&interval={interval}"
    raw = _fetch_json(url, YF_HEADERS, cache_name=cache_name, ttl_sec=900)
    res = raw["chart"]["result"][0]
    meta = res.get("meta", {})
    ts = res.get("timestamp", [])
    q = res["indicators"]["quote"][0]
    adj = res["indicators"].get("adjclose", [{}])[0].get("adjclose")
    closes = adj if adj else q.get("close", [])
    pairs = [(t, float(c)) for t, c in zip(ts, closes) if c is not None]
    return {
        "symbol": symbol,
        "name": meta.get("shortName") or meta.get("longName") or symbol,
        "currency": meta.get("currency", "USD"),
        "price": float(meta.get("regularMarketPrice") or (pairs[-1][1] if pairs else 0.0)),
        "high52w": float(meta.get("fiftyTwoWeekHigh") or 0.0),
        "low52w": float(meta.get("fiftyTwoWeekLow") or 0.0),
        "series": pairs,
    }


def fetch_market_context():
    """Fetch 60-month S&P 500, S&P 600, and latest 10-Yr Treasury yield (^TNX)."""
    ctx = {"rf": 0.0414, "sp500": [], "sp600": []}
    try:
        tnx = fetch_yahoo_chart("^TNX", "1y", "1mo")
        if tnx["price"] > 0:
            ctx["rf"] = tnx["price"] / 100.0
    except Exception:
        pass
    for key, sym in [("sp500", "^GSPC"), ("sp600", "^SP600")]:
        try:
            ch = fetch_yahoo_chart(sym, "5y", "1mo")
            ctx[key] = ch["series"]
        except Exception:
            pass
    return ctx


def _extract_annual_tag(facts_gaap, tag_list, unit_keys=("USD", "USD/shares", "shares"), scale=1.0):
    """Return {fy_int: float_val} across 10-K annual filings for the first/best matching tag."""
    by_year = {}
    for tag in tag_list:
        node = facts_gaap.get(tag)
        if not node:
            continue
        units = node.get("units", {})
        ukey = next((u for u in unit_keys if u in units), None)
        if not ukey:
            continue
        for obs in units[ukey]:
            if obs.get("form") not in ("10-K", "10-K/A"):
                continue
            val = obs.get("val")
            end = obs.get("end", "")
            start = obs.get("start", "")
            fp = obs.get("fp", "")
            if val is None or not end:
                continue
            # Duration items should span roughly a full fiscal year (>= 300 days) if start present
            if start:
                try:
                    y1, m1, d1 = map(int, start.split("-"))
                    y2, m2, d2 = map(int, end.split("-"))
                    days = (y2 - y1) * 365 + (m2 - m1) * 30 + (d2 - d1)
                    if days < 300 or days > 400:
                        continue
                except Exception:
                    continue
            yr = int(end[:4])
            # Prefer month >= 6 belonging to that fiscal year; if Jan-Mar year-end, attribute to prior year
            mon = int(end[5:7])
            if mon <= 3:
                yr -= 1
            filed = obs.get("filed", "")
            # Prefer later filing / explicitly FY tagged
            score = (1 if fp == "FY" else 0, filed)
            if yr not in by_year or score > by_year[yr][0]:
                by_year[yr] = (score, float(val) / scale)
        if by_year:
            break
    return {yr: v for yr, (_, v) in by_year.items()}


def fetch_company_dataset(symbol, prefer_seed=True):
    """
    Build unified 6+ year financial + market dataset ($ millions) for any US stock.
    Uses verified Bloomberg/10-K workbook seed for GPI/ABG when available, overlaid with live Yahoo price/technicals.
    """
    sym = symbol.strip().upper()
    seed = load_workbook_seed()

    # Fetch live Yahoo price & history (5y monthly + 1y daily)
    yf_monthly = None
    yf_daily = None
    live_error = None
    try:
        yf_monthly = fetch_yahoo_chart(sym, "5y", "1mo")
        yf_daily = fetch_yahoo_chart(sym, "1y", "1d")
    except Exception as e:
        live_error = str(e)

    if prefer_seed and sym in seed:
        ds = dict(seed[sym])
        ds["symbol"] = sym
        ds["name"] = "Group 1 Automotive, Inc." if sym == "GPI" else "Asbury Automotive Group, Inc."
        ds["source"] = "Verified Bloomberg/10-K Workbook + Live Yahoo Market Feed" if yf_daily else "Verified Bloomberg/10-K Workbook"
        ds["monthly_prices"] = yf_monthly["series"] if yf_monthly else []
        ds["daily_prices"] = yf_daily["series"] if yf_daily else []
        ds["live_price"] = yf_daily["price"] if yf_daily else ds["year_end_prices"][-1]
        ds["high52w"] = yf_daily["high52w"] if yf_daily else max(ds["year_end_prices"][-2:])
        ds["low52w"] = yf_daily["low52w"] if yf_daily else min(ds["year_end_prices"][-2:])
        return ds

    cik, entity_name = get_cik_for_ticker(sym)
    if not cik:
        raise ValueError(f"Ticker '{sym}' not found in SEC EDGAR company list.")

    cf = _fetch_json(
        f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
        SEC_HEADERS,
        cache_name=f"sec_cf_{cik}.json",
        ttl_sec=43200,
    )
    gaap = cf.get("facts", {}).get("us-gaap", {})
    dei = cf.get("facts", {}).get("dei", {})

    rev = _extract_annual_tag(gaap, [
        "RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues",
        "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax"
    ], ("USD",), 1e6)
    cogs = _extract_annual_tag(gaap, [
        "CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold", "CostOfServices"
    ], ("USD",), 1e6)
    ebit = _extract_annual_tag(gaap, ["OperatingIncomeLoss"], ("USD",), 1e6)
    da = _extract_annual_tag(gaap, [
        "DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "Depreciation"
    ], ("USD",), 1e6)
    int_exp = _extract_annual_tag(gaap, [
        "InterestExpense", "InterestExpenseDebt", "InterestAndDebtExpense"
    ], ("USD",), 1e6)
    pretax = _extract_annual_tag(gaap, [
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"
    ], ("USD",), 1e6)
    tax = _extract_annual_tag(gaap, ["IncomeTaxExpenseBenefit"], ("USD",), 1e6)
    ni = _extract_annual_tag(gaap, ["NetIncomeLoss", "ProfitLoss"], ("USD",), 1e6)
    eps = _extract_annual_tag(gaap, ["EarningsPerShareDiluted", "EarningsPerShareBasic"], ("USD/shares",), 1.0)
    dps = _extract_annual_tag(gaap, ["CommonStockDividendsPerShareDeclared", "CommonStockDividendsPerShareCashPaid"], ("USD/shares",), 1.0)

    cash = _extract_annual_tag(gaap, [
        "CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"
    ], ("USD",), 1e6)
    st_inv = _extract_annual_tag(gaap, ["MarketableSecuritiesCurrent", "ShortTermInvestments"], ("USD",), 1e6)
    ar = _extract_annual_tag(gaap, ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"], ("USD",), 1e6)
    inv = _extract_annual_tag(gaap, ["InventoryNet", "Inventories"], ("USD",), 1e6)
    ca = _extract_annual_tag(gaap, ["AssetsCurrent"], ("USD",), 1e6)
    ta = _extract_annual_tag(gaap, ["Assets"], ("USD",), 1e6)
    ap = _extract_annual_tag(gaap, ["AccountsPayableCurrent"], ("USD",), 1e6)
    cl = _extract_annual_tag(gaap, ["LiabilitiesCurrent"], ("USD",), 1e6)
    st_debt = _extract_annual_tag(gaap, [
        "ShortTermBorrowings", "DebtCurrent", "LongTermDebtCurrent", "NotesPayableCurrent"
    ], ("USD",), 1e6)
    lt_debt = _extract_annual_tag(gaap, [
        "LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermDebt"
    ], ("USD",), 1e6)
    eq = _extract_annual_tag(gaap, [
        "StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"
    ], ("USD",), 1e6)
    shares = _extract_annual_tag(gaap, ["WeightedAverageNumberOfDilutedSharesOutstanding"], ("shares",), 1e6)
    if not shares:
        shares = _extract_annual_tag(dei, ["EntityCommonStockSharesOutstanding"], ("shares",), 1e6)

    ocf = _extract_annual_tag(gaap, ["NetCashProvidedByUsedInOperatingActivities"], ("USD",), 1e6)
    capex = _extract_annual_tag(gaap, [
        "PaymentsToAcquirePropertyPlantAndEquipment", "CapitalExpendituresIncurredButNotYetPaid"
    ], ("USD",), 1e6)
    acq = _extract_annual_tag(gaap, ["PaymentsToAcquireBusinessesNetOfCashAcquired"], ("USD",), 1e6)
    div_paid = _extract_annual_tag(gaap, [
        "PaymentsOfDividendsCommonStock", "PaymentsOfDividends"
    ], ("USD",), 1e6)
    buybacks = _extract_annual_tag(gaap, ["PaymentsForRepurchaseOfCommonStock"], ("USD",), 1e6)

    years = sorted(rev.keys())[-6:]
    del cf, gaap, dei
    gc.collect()
    if len(years) < 3:
        raise ValueError(f"Insufficient annual SEC 10-K revenue years found for '{sym}' ({years}).")

    def vec(d, default=0.0):
        return [round(d.get(y, default), 4) for y in years]

    # Yearly approximate year-end prices from Yahoo monthly series
    m_series = yf_monthly["series"] if yf_monthly else []
    ye_prices = []
    for y in years:
        matched = [p for ts, p in m_series if int(time.gmtime(ts).tm_year) == y]
        ye_prices.append(round(matched[-1], 2) if matched else (yf_daily["price"] if yf_daily else 0.0))

    revs = vec(rev)
    cogs_v = vec(cogs)
    ebits = vec(ebit)
    das = vec(da)
    ebitdas = [round(e + d, 2) for e, d in zip(ebits, das)]
    cash_v = [round(c + s, 2) for c, s in zip(vec(cash), vec(st_inv))]
    st_v = vec(st_debt)
    lt_v = vec(lt_debt)
    net_debt_v = [round((st + lt) - c, 2) for st, lt, c in zip(st_v, lt_v, cash_v)]
    ocf_v = vec(ocf)
    capex_v = vec(capex)
    fcf_v = [round(o - cx, 2) for o, cx in zip(ocf_v, capex_v)]
    sh_v = vec(shares, 1.0)
    div_p = vec(div_paid)
    dps_v = vec(dps)
    # Fallback DPS from Dividends Paid / Shares if per-share tag missing
    dps_v = [round(dp if dp > 0 else (p / sh if sh > 0 else 0.0), 4) for dp, p, sh in zip(dps_v, div_p, sh_v)]

    return {
        "symbol": sym,
        "name": (yf_monthly or {}).get("name") or entity_name or sym,
        "source": "Live SEC EDGAR XBRL (10-K) + Yahoo Finance Market Feed",
        "years": years,
        "revenue": revs,
        "cogs": cogs_v,
        "rd": [0.0] * len(years),
        "interest_exp": vec(int_exp),
        "pretax_income": vec(pretax),
        "tax_expense": vec(tax),
        "net_income": vec(ni),
        "eps": vec(eps),
        "ebitda": ebitdas,
        "ebit": ebits,
        "dps": dps_v,
        "cash_st": cash_v,
        "ar": vec(ar),
        "inventory": vec(inv),
        "current_assets": vec(ca),
        "total_assets": vec(ta),
        "ap": vec(ap),
        "st_debt": st_v,
        "st_leases": [0.0] * len(years),
        "current_liab": vec(cl),
        "lt_debt": lt_v,
        "lt_leases": [0.0] * len(years),
        "total_equity": vec(eq),
        "shares": sh_v,
        "net_debt": net_debt_v,
        "ocf": ocf_v,
        "capex_neg": [-x for x in capex_v],
        "acq_neg": [-x for x in vec(acq)],
        "div_paid_neg": [-x for x in div_p],
        "debt_issued": [0.0] * len(years),
        "buybacks_neg": [-x for x in vec(buybacks)],
        "fcf": fcf_v,
        "year_end_prices": ye_prices,
        "monthly_prices": m_series,
        "daily_prices": yf_daily["series"] if yf_daily else [],
        "live_price": yf_daily["price"] if yf_daily else ye_prices[-1],
        "high52w": yf_daily["high52w"] if yf_daily else max(ye_prices),
        "low52w": yf_daily["low52w"] if yf_daily else min(ye_prices),
        "live_error": live_error,
    }


def parse_uploaded_workbook(xlsx_bytes):
    """Parse an uploaded Excel workbook formatted like ACF DATA V1 (Main Comp / Benchmark Comp)."""
    import io
    NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as z:
        ss = [''.join(t.text or '' for t in si.iter('{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t'))
              for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', NS)]
        wb = ET.fromstring(z.read('xl/workbook.xml'))
        rels = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
        rmap = {r.attrib['Id']: r.attrib['Target'] for r in rels}
        out_tabs = []
        for sh in wb.findall('.//m:sheet', NS):
            name = sh.attrib['name']
            rid = sh.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']
            t = rmap[rid].lstrip('/')
            if not t.startswith('xl/'): t = 'xl/' + t
            root = ET.fromstring(z.read(t))
            cells = {}
            for c in root.findall('.//m:c', NS):
                v = c.find('m:v', NS)
                if v is not None and v.text:
                    cells[c.attrib['r']] = ss[int(v.text)] if c.attrib.get('t') == 's' else v.text
            out_tabs.append((name, cells))
    return {"tabs": [n for n, _ in out_tabs]}
