"""Live US earnings calendar, technical enrichment, financial background, and outcome tracking."""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
import yfinance as yf

from .indicators import compute_all_indicators

logger = logging.getLogger(__name__)

NASDAQ_EARNINGS_URL = "https://api.nasdaq.com/api/calendar/earnings"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.nasdaq.com",
    "Referer": "https://www.nasdaq.com/",
}

EXCHANGE_MAP = {
    "NMS": "NASDAQ",
    "NGM": "NASDAQ",
    "NCM": "NASDAQ",
    "NAS": "NASDAQ",
    "NASDAQ": "NASDAQ",
    "NYQ": "NYSE",
    "NYSE": "NYSE",
    "ASE": "AMEX",
    "AMEX": "AMEX",
    "PCX": "NYSE ARCA",
    "BTS": "CBOE",
}

US_ALLOWED_EXCHANGES = {"NASDAQ", "NYSE", "AMEX", "NYSE ARCA", "CBOE"}

# Simple in-memory TTL cache: key -> (expires_at, data)
_CACHE: Dict[str, Tuple[float, Any]] = {}


def _cache_get(key: str) -> Optional[Any]:
    entry = _CACHE.get(key)
    if not entry:
        return None
    expires_at, val = entry
    if time.time() > expires_at:
        _CACHE.pop(key, None)
        return None
    return val


def _cache_set(key: str, val: Any, ttl_seconds: int = 900) -> None:
    _CACHE[key] = (time.time() + ttl_seconds, val)


def _normalize_timing(raw_time: Optional[str]) -> str:
    if not raw_time:
        return "TBD"
    t = raw_time.lower()
    if "pre" in t or "before" in t or "bmo" in t:
        return "BMO"
    if "after" in t or "amc" in t:
        return "AMC"
    return "TBD"


def _parse_market_cap_str(mc_str: Optional[str]) -> Optional[float]:
    if not mc_str or mc_str in ("N/A", "--", ""):
        return None
    cleaned = mc_str.replace("$", "").replace(",", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


def _trading_days_between(start_d: date, end_d: date) -> int:
    """Count weekdays between start_d (exclusive) and end_d (inclusive)."""
    if end_d <= start_d:
        return 0
    count = 0
    cur = start_d + timedelta(days=1)
    while cur <= end_d:
        if cur.weekday() < 5:
            count += 1
        cur += timedelta(days=1)
    return count


def fetch_nasdaq_calendar_for_date(target_date: str) -> List[Dict[str, Any]]:
    cache_key = f"nasdaq_cal:{target_date}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        resp = requests.get(
            NASDAQ_EARNINGS_URL,
            params={"date": target_date},
            headers=HEADERS,
            timeout=12,
        )
        if resp.status_code != 200:
            return []
        payload = resp.json() or {}
        rows = ((payload.get("data") or {}).get("rows")) or []
        parsed = []
        for r in rows:
            sym = (r.get("symbol") or "").strip().upper()
            if not sym or "/" in sym or "^" in sym or "." in sym and len(sym.split(".")[-1]) > 2:
                # Skip warrants/preferreds with unusual symbols if malformed
                if not sym:
                    continue
            parsed.append(
                {
                    "ticker": sym,
                    "company_name": (r.get("name") or "").strip(),
                    "earnings_date": target_date,
                    "report_timing": _normalize_timing(r.get("time")),
                    "eps_forecast": r.get("epsForecast") or None,
                    "num_estimates": r.get("noOfEsts") or None,
                    "fiscal_quarter": r.get("fiscalQuarterEnding") or None,
                    "last_year_eps": r.get("lastYearEPS") or None,
                    "calendar_market_cap": _parse_market_cap_str(r.get("marketCap")),
                }
            )
        _cache_set(cache_key, parsed, ttl_seconds=1800)
        return parsed
    except Exception as exc:
        logger.warning("Failed fetching Nasdaq calendar for %s: %s", target_date, exc)
        return []


def fetch_upcoming_calendar(lookahead_trading_days: int = 7, include_today: bool = True) -> List[Dict[str, Any]]:
    """Fetch upcoming US earnings calendar across the next N trading days."""
    today = datetime.now().date()
    dates_to_fetch: List[Tuple[str, int]] = []
    trading_count = 0
    offset = 0 if include_today else 1

    while trading_count <= lookahead_trading_days and offset < 18:
        d = today + timedelta(days=offset)
        if d.weekday() < 5:
            td_away = _trading_days_between(today, d)
            if td_away <= lookahead_trading_days:
                dates_to_fetch.append((d.strftime("%Y-%m-%d"), td_away))
            trading_count += 1
        offset += 1

    all_rows: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fetch_nasdaq_calendar_for_date, d_str): (d_str, td_away) for d_str, td_away in dates_to_fetch}
        for fut in as_completed(futures):
            d_str, td_away = futures[fut]
            rows = fut.result() or []
            for row in rows:
                row["days_before_earnings"] = td_away
                all_rows.append(row)

    # Deduplicate by (earnings_date, ticker)
    seen = set()
    unique_rows = []
    for r in sorted(all_rows, key=lambda x: (x["earnings_date"], x["ticker"])):
        key = (r["earnings_date"], r["ticker"])
        if key not in seen:
            seen.add(key)
            unique_rows.append(r)
    return unique_rows


def _safe_float(val: Any, mult: float = 1.0, decimals: int = 2) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if pd.isna(f):
            return None
        return round(f * mult, decimals)
    except (TypeError, ValueError):
        return None


def enrich_ticker(
    ticker: str,
    base_item: Optional[Dict[str, Any]] = None,
    rel_vol_threshold: float = 1.0,
    include_chart: bool = False,
) -> Optional[Dict[str, Any]]:
    """Fetch OHLCV, technical indicators, float/ownership, and financial background for one ticker."""
    cache_key = f"ticker_raw:{ticker}"
    raw_cached = _cache_get(cache_key)

    if raw_cached is None:
        try:
            yf_symbol = ticker.replace(".", "-")
            tk = yf.Ticker(yf_symbol)
            hist = tk.history(period="2y", interval="1d", auto_adjust=False)
            if hist is None or hist.empty or len(hist) < 20:
                return None

            info = {}
            try:
                info = tk.info or {}
            except Exception:
                info = {}

            past_earnings: List[Dict[str, Any]] = []
            past_dates_only: List[str] = []
            inferred_timing: Optional[str] = None
            try:
                ed_df = tk.get_earnings_dates(limit=12)
                if ed_df is not None and not ed_df.empty:
                    now_ts = pd.Timestamp.now(tz=ed_df.index.tz) if ed_df.index.tz else pd.Timestamp.now()
                    for dt_idx, erow in ed_df.iterrows():
                        dt_str = dt_idx.strftime("%Y-%m-%d")
                        hr = dt_idx.hour
                        if dt_idx >= now_ts - pd.Timedelta(days=1) and inferred_timing is None:
                            if hr < 12:
                                inferred_timing = "BMO"
                            elif hr >= 15:
                                inferred_timing = "AMC"
                        if pd.notna(erow.get("Reported EPS")) or dt_idx < now_ts:
                            past_dates_only.append(dt_str)
                            past_earnings.append(
                                {
                                    "date": dt_str,
                                    "eps_estimate": _safe_float(erow.get("EPS Estimate"), 1.0, 2),
                                    "reported_eps": _safe_float(erow.get("Reported EPS"), 1.0, 2),
                                    "surprise_pct": _safe_float(erow.get("Surprise(%)"), 1.0, 2),
                                }
                            )
            except Exception:
                pass

            raw_cached = {
                "hist": hist,
                "info": info,
                "past_earnings": past_earnings,
                "past_dates_only": past_dates_only,
                "inferred_timing": inferred_timing,
            }
            _cache_set(cache_key, raw_cached, ttl_seconds=900)
        except Exception as exc:
            logger.debug("Error enriching %s: %s", ticker, exc)
            return None

    hist = raw_cached["hist"]
    info = raw_cached["info"]
    past_earnings = raw_cached["past_earnings"]
    past_dates_only = raw_cached["past_dates_only"]
    inferred_timing = raw_cached["inferred_timing"]

    raw_exch = (info.get("exchange") or "").upper()
    exchange = EXCHANGE_MAP.get(raw_exch, raw_exch or "US")

    tech = compute_all_indicators(
        hist,
        past_earnings_dates=past_dates_only,
        rel_vol_threshold=rel_vol_threshold,
    )
    if not tech:
        return None

    # Merge historical 1d price move into past_earnings
    moves_by_date = {m["date"]: m["move_pct"] for m in tech.get("earnings_moves_history", [])}
    past_earnings_enriched = []
    for pe in past_earnings[:8]:
        item = dict(pe)
        item["price_move_pct"] = moves_by_date.get(pe["date"])
        past_earnings_enriched.append(item)

    float_shares_raw = info.get("floatShares") or info.get("sharesOutstanding")
    shares_float_m = round(float(float_shares_raw) / 1_000_000.0, 2) if float_shares_raw else None

    inst_own = _safe_float(info.get("heldPercentInstitutions"), mult=100.0, decimals=2)
    short_float = _safe_float(info.get("shortPercentOfFloat"), mult=100.0, decimals=2)

    market_cap = info.get("marketCap") or (base_item.get("calendar_market_cap") if base_item else None)
    timing = (base_item or {}).get("report_timing") or "TBD"
    if timing == "TBD" and inferred_timing:
        timing = inferred_timing

    result: Dict[str, Any] = {
        "ticker": ticker,
        "company_name": info.get("shortName") or info.get("longName") or (base_item or {}).get("company_name") or ticker,
        "exchange": exchange,
        "sector": info.get("sector") or "N/A",
        "industry": info.get("industry") or "N/A",
        "earnings_date": (base_item or {}).get("earnings_date"),
        "days_before_earnings": (base_item or {}).get("days_before_earnings", 0),
        "report_timing": timing,
        "eps_forecast": (base_item or {}).get("eps_forecast"),
        "num_estimates": (base_item or {}).get("num_estimates"),
        "fiscal_quarter": (base_item or {}).get("fiscal_quarter"),
        "price": tech["price"],
        "perf_quarter": tech["perf_quarter"],
        "perf_breakdown": tech["perf_breakdown"],
        "earnings_volatility": tech["earnings_volatility"],
        "dmi": tech["dmi"],
        "di_plus": tech["di_plus"],
        "di_minus": tech["di_minus"],
        "adx": tech["adx"],
        "rsi": tech["rsi"],
        "rel_vol_ratio": tech["rel_vol_ratio"],
        "rel_vol_label": tech["rel_vol_label"],
        "volatility_weekly": tech["volatility_weekly"],
        "ema_200": tech["ema_200"],
        "above_ema_200": tech["above_ema_200"],
        "shares_float": shares_float_m,
        "inst_ownership": inst_own,
        "short_float": short_float,
        "perf_others_score": tech["perf_others_score"],
        "perf_others_total": tech["perf_others_total"],
        # Background financial metrics
        "market_cap": market_cap,
        "pe_ratio": _safe_float(info.get("trailingPE"), 1.0, 2),
        "forward_pe": _safe_float(info.get("forwardPE"), 1.0, 2),
        "revenue_growth": _safe_float(info.get("revenueGrowth"), 100.0, 2),
        "profit_margin": _safe_float(info.get("profitMargins"), 100.0, 2),
        "operating_margin": _safe_float(info.get("operatingMargins"), 100.0, 2),
        "debt_to_equity": _safe_float(info.get("debtToEquity"), 1.0, 2),
        "free_cash_flow": info.get("freeCashflow"),
        "total_cash": info.get("totalCash"),
        "total_debt": info.get("totalDebt"),
        "target_mean_price": _safe_float(info.get("targetMeanPrice"), 1.0, 2),
        "recommendation": (info.get("recommendationKey") or "none").upper(),
        "past_earnings": past_earnings_enriched,
    }

    if include_chart:
        result["candles"] = tech["candles"]
        result["ema_200_series"] = tech["ema_200_series"]

    return result


def scan_upcoming_earnings(
    lookahead_days: int = 7,
    rel_vol_threshold: float = 1.0,
    allowed_exchanges: Optional[List[str]] = None,
    max_candidates: int = 220,
) -> List[Dict[str, Any]]:
    """Fetch upcoming US earnings calendar and enrich each candidate concurrently."""
    calendar_rows = fetch_upcoming_calendar(lookahead_trading_days=lookahead_days, include_today=True)
    # Prioritize larger market-cap / forecast-covered stocks first if list is huge
    calendar_rows.sort(
        key=lambda r: (
            r.get("days_before_earnings", 99),
            -(r.get("calendar_market_cap") or 0.0),
        )
    )
    candidates = calendar_rows[:max_candidates]
    ex_set = {e.upper() for e in (allowed_exchanges or ["NYSE", "NASDAQ", "AMEX"])}

    enriched_list: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [
            pool.submit(enrich_ticker, row["ticker"], row, rel_vol_threshold, False)
            for row in candidates
        ]
        for fut in as_completed(futures):
            try:
                res = fut.result()
                if not res:
                    continue
                if ex_set and res.get("exchange") not in ex_set and res.get("exchange") not in US_ALLOWED_EXCHANGES:
                    continue
                enriched_list.append(res)
            except Exception:
                continue

    enriched_list.sort(key=lambda x: (x.get("earnings_date") or "9999-99-99", x.get("ticker") or ""))
    return enriched_list


def compute_outcome_for_record(
    ticker: str,
    earnings_date_str: str,
    price_at_scan: Optional[float],
) -> Optional[Dict[str, Any]]:
    """Fetch post-scan and post-earnings prices for historical performance evaluation."""
    if not price_at_scan or price_at_scan <= 0:
        return None
    try:
        ed = pd.Timestamp(earnings_date_str).normalize()
        start_dt = (ed - pd.Timedelta(days=10)).strftime("%Y-%m-%d")
        tk = yf.Ticker(ticker.replace(".", "-"))
        hist = tk.history(start=start_dt, interval="1d", auto_adjust=False)
        if hist is None or hist.empty:
            return None

        idx = pd.to_datetime(hist.index).tz_localize(None).normalize()
        closes = hist["Close"].astype(float).values

        # Latest price
        latest_price = round(float(closes[-1]), 2)
        current_ret = round(((latest_price / price_at_scan) - 1.0) * 100.0, 2)

        # Find pre-earnings close (last trading day <= ed if AMC, or < ed if before; use day <= ed)
        pre_mask = idx <= ed
        post_mask = idx > ed

        pre_close = round(float(closes[pre_mask][-1]), 2) if pre_mask.any() else None
        post_closes = closes[post_mask]

        post_1d = round(float(post_closes[0]), 2) if len(post_closes) >= 1 else None
        post_5d = round(float(post_closes[4]), 2) if len(post_closes) >= 5 else None
        post_30d = round(float(post_closes[21]), 2) if len(post_closes) >= 22 else None

        def pct(target: Optional[float]) -> Optional[float]:
            if target is None:
                return None
            return round(((target / price_at_scan) - 1.0) * 100.0, 2)

        return {
            "pre_earnings_close": pre_close,
            "post_1d_close": post_1d,
            "post_5d_close": post_5d,
            "post_30d_close": post_30d,
            "latest_price": latest_price,
            "pre_earnings_return_pct": pct(pre_close),
            "post_1d_return_pct": pct(post_1d),
            "post_5d_return_pct": pct(post_5d),
            "current_return_pct": current_ret,
        }
    except Exception as exc:
        logger.debug("Outcome refresh error for %s: %s", ticker, exc)
        return None
