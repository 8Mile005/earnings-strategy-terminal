"""Live 3-source US earnings calendar (TradingView + Nasdaq + Yahoo Finance), technical enrichment, and outcome tracking."""

from __future__ import annotations

import gc
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
import requests
import yfinance as yf

from .indicators import compute_all_indicators

logger = logging.getLogger(__name__)

NY_TZ = ZoneInfo("America/New_York")

NASDAQ_EARNINGS_URL = "https://api.nasdaq.com/api/calendar/earnings"
TV_SCAN_URL = "https://scanner.tradingview.com/america/scan"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.nasdaq.com",
    "Referer": "https://www.nasdaq.com/",
}

TV_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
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

# Major US Equity Market Holidays (NYSE / NASDAQ closed)
US_MARKET_HOLIDAYS: Set[date] = {
    date(2025, 1, 1), date(2025, 1, 20), date(2025, 2, 17), date(2025, 4, 18),
    date(2025, 5, 26), date(2025, 6, 19), date(2025, 7, 4), date(2025, 9, 1),
    date(2025, 11, 27), date(2025, 12, 25),
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3),
    date(2026, 5, 25), date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7),
    date(2026, 11, 26), date(2026, 12, 25),
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26),
    date(2027, 5, 31), date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6),
    date(2027, 11, 25), date(2027, 12, 24),
}

def ny_now() -> datetime:
    return datetime.now(NY_TZ)


def ny_today() -> date:
    return ny_now().date()


def is_us_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in US_MARKET_HOLIDAYS


def trading_days_between(start_d: date, end_d: date) -> int:
    """Count US market trading days between start_d (exclusive) and end_d (inclusive)."""
    if end_d <= start_d:
        return 0
    count = 0
    cur = start_d + timedelta(days=1)
    while cur <= end_d:
        if is_us_trading_day(cur):
            count += 1
        cur += timedelta(days=1)
    return count


# Bounded in-memory TTL cache: key -> (expires_at, data)
_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Tuple[float, Any]] = {}
_MAX_CACHE_ITEMS = 160


def _cache_get(key: str) -> Optional[Any]:
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if not entry:
            return None
        expires_at, val = entry
        if time.time() > expires_at:
            _CACHE.pop(key, None)
            return None
        return val


def _cache_set(key: str, val: Any, ttl_seconds: int = 900) -> None:
    now = time.time()
    with _CACHE_LOCK:
        if len(_CACHE) >= _MAX_CACHE_ITEMS:
            expired = [k for k, (exp, _) in _CACHE.items() if now > exp]
            for k in expired:
                _CACHE.pop(k, None)
            while len(_CACHE) >= _MAX_CACHE_ITEMS:
                oldest = next(iter(_CACHE))
                _CACHE.pop(oldest, None)
        _CACHE[key] = (now + ttl_seconds, val)


def clear_market_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()
    gc.collect()


def _normalize_timing(raw_time: Optional[str]) -> str:
    if not raw_time:
        return "TBD"
    t = raw_time.lower()
    if "pre" in t or "before" in t or "bmo" in t:
        return "BMO"
    if "after" in t or "amc" in t:
        return "AMC"
    return "TBD"


def _timing_from_ny_hour(hr: int) -> str:
    if hr < 12:
        return "BMO"
    if hr >= 15:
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


def _is_clean_common_symbol(sym: str) -> bool:
    if not sym:
        return False
    # Exclude preferred shares, warrants, units, indices (e.g., ATH/PE, BRK/A, ^GSPC)
    if "/" in sym or "^" in sym or "+" in sym or "=" in sym:
        return False
    if len(sym) > 5 and "." not in sym:
        # Often warrants/rights like ABCDW or SPAC units; allow 5-letter common stocks
        return False
    return True


def fetch_tradingview_calendar(start_d: date, end_d: date) -> Dict[str, Dict[str, Any]]:
    """Fetch upcoming US common stock earnings from TradingView America Scanner in NY timezone."""
    cache_key = f"tv_cal:{start_d}:{end_d}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    start_ts = int(datetime(start_d.year, start_d.month, start_d.day, 0, 0, tzinfo=NY_TZ).timestamp())
    end_ts = int(datetime(end_d.year, end_d.month, end_d.day, 23, 59, 59, tzinfo=NY_TZ).timestamp())

    payload = {
        "columns": [
            "name",
            "description",
            "exchange",
            "type",
            "close",
            "earnings_release_next_date",
            "market_cap_basic",
        ],
        "filter": [
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ", "AMEX"]},
            {"left": "type", "operation": "equal", "right": "stock"},
            {"left": "earnings_release_next_date", "operation": "in_range", "right": [start_ts, end_ts]},
        ],
        "sort": {"sortBy": "earnings_release_next_date", "sortOrder": "asc"},
        "range": [0, 350],
    }

    results: Dict[str, Dict[str, Any]] = {}
    try:
        resp = requests.post(TV_SCAN_URL, json=payload, headers=TV_HEADERS, timeout=14)
        if resp.status_code != 200:
            logger.warning("TradingView scanner HTTP %s", resp.status_code)
            return results
        rows = (resp.json() or {}).get("data") or []
        for item in rows:
            vals = item.get("d") or []
            if len(vals) < 7:
                continue
            sym, desc, exch, typ, close_p, ts, mcap = vals
            sym = (sym or "").strip().upper()
            if not _is_clean_common_symbol(sym) or ts is None:
                continue
            dt_ny = datetime.fromtimestamp(float(ts), tz=NY_TZ)
            d_str = dt_ny.strftime("%Y-%m-%d")
            timing = _timing_from_ny_hour(dt_ny.hour)
            results[sym] = {
                "ticker": sym,
                "company_name": (desc or "").strip(),
                "exchange": (exch or "US").upper(),
                "earnings_date": d_str,
                "report_timing": timing,
                "tv_time_ny": dt_ny.strftime("%H:%M %Z"),
                "calendar_market_cap": float(mcap) if mcap is not None else None,
                "tv_close": float(close_p) if close_p is not None else None,
            }
        _cache_set(cache_key, results, ttl_seconds=900)
    except Exception as exc:
        logger.warning("Failed fetching TradingView earnings calendar: %s", exc)
    return results


def fetch_tradingview_dates_for_symbols(symbols: List[str]) -> Dict[str, str]:
    """Batch-lookup TradingView earnings_release_next_date for arbitrary tickers to catch stale Nasdaq dates."""
    if not symbols:
        return {}
    tv_tickers = []
    for sym in symbols:
        for ex in ("NASDAQ", "NYSE", "AMEX"):
            tv_tickers.append(f"{ex}:{sym}")

    out: Dict[str, str] = {}
    # Query in chunks of 120
    for i in range(0, len(tv_tickers), 120):
        chunk = tv_tickers[i:i + 120]
        payload = {
            "symbols": {"tickers": chunk},
            "columns": ["name", "earnings_release_next_date"],
        }
        try:
            resp = requests.post(TV_SCAN_URL, json=payload, headers=TV_HEADERS, timeout=12)
            if resp.status_code != 200:
                continue
            for item in (resp.json() or {}).get("data") or []:
                vals = item.get("d") or []
                if len(vals) >= 2 and vals[1] is not None:
                    sym = (vals[0] or "").strip().upper()
                    dt_ny = datetime.fromtimestamp(float(vals[1]), tz=NY_TZ)
                    out[sym] = dt_ny.strftime("%Y-%m-%d")
        except Exception:
            continue
    return out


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
            if not _is_clean_common_symbol(sym):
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
        _cache_set(cache_key, parsed, ttl_seconds=900)
        return parsed
    except Exception as exc:
        logger.warning("Failed fetching Nasdaq calendar for %s: %s", target_date, exc)
        return []


def fetch_upcoming_calendar(
    lookahead_trading_days: int = 7,
    include_today: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Build a reconciled 2-source pre-enrichment calendar (TradingView + Nasdaq) in America/New_York time.
    Returns (candidate_rows, audit_info).
    """
    today_ny = ny_today()
    dates_to_fetch: List[Tuple[str, int]] = []
    trading_count = 0
    offset = 0 if include_today else 1

    while trading_count <= lookahead_trading_days and offset < 21:
        d = today_ny + timedelta(days=offset)
        if is_us_trading_day(d):
            td_away = trading_days_between(today_ny, d)
            if td_away <= lookahead_trading_days:
                dates_to_fetch.append((d.strftime("%Y-%m-%d"), td_away))
            trading_count += 1
        offset += 1

    valid_dates = {d_str: td for d_str, td in dates_to_fetch}
    end_d = datetime.strptime(dates_to_fetch[-1][0], "%Y-%m-%d").date() if dates_to_fetch else (today_ny + timedelta(days=10))

    # Fetch TradingView + Nasdaq concurrently
    tv_map: Dict[str, Dict[str, Any]] = {}
    nasdaq_by_sym: Dict[str, Dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=7) as pool:
        tv_fut = pool.submit(fetch_tradingview_calendar, today_ny, end_d)
        nq_futs = {pool.submit(fetch_nasdaq_calendar_for_date, d_str): d_str for d_str, _ in dates_to_fetch}
        tv_map = tv_fut.result() or {}
        for fut in as_completed(nq_futs):
            for row in (fut.result() or []):
                sym = row["ticker"]
                # Keep earliest date if duplicated
                if sym not in nasdaq_by_sym or row["earnings_date"] < nasdaq_by_sym[sym]["earnings_date"]:
                    nasdaq_by_sym[sym] = row

    # Cross-check Nasdaq-only tickers against TradingView to reject stale/phantom Nasdaq dates (e.g. KT)
    nasdaq_only_syms = [s for s in nasdaq_by_sym if s not in tv_map]
    tv_lookup = fetch_tradingview_dates_for_symbols(nasdaq_only_syms) if nasdaq_only_syms else {}

    rejected_stale: List[Dict[str, str]] = []
    merged: Dict[str, Dict[str, Any]] = {}

    # 1. Start with TradingView stock entries inside valid trading dates
    for sym, tv_row in tv_map.items():
        d_str = tv_row["earnings_date"]
        if d_str not in valid_dates:
            # Map weekend/holiday timestamps to next trading day only if within window? No, TradingView uses exact trading dates.
            continue
        nq = nasdaq_by_sym.get(sym)
        sources = ["TV"]
        timing = tv_row["report_timing"]
        if nq:
            nq_d = nq["earnings_date"]
            try:
                diff_days = abs((datetime.strptime(d_str, "%Y-%m-%d").date() - datetime.strptime(nq_d, "%Y-%m-%d").date()).days)
            except ValueError:
                diff_days = 99
            if diff_days <= 2:
                sources.append("Nasdaq")
                if nq["report_timing"] != "TBD":
                    timing = nq["report_timing"]

        merged[sym] = {
            "ticker": sym,
            "company_name": (nq or {}).get("company_name") or tv_row["company_name"],
            "exchange": tv_row["exchange"],
            "earnings_date": d_str,
            "days_before_earnings": valid_dates[d_str],
            "report_timing": timing,
            "eps_forecast": (nq or {}).get("eps_forecast"),
            "num_estimates": (nq or {}).get("num_estimates"),
            "fiscal_quarter": (nq or {}).get("fiscal_quarter"),
            "last_year_eps": (nq or {}).get("last_year_eps"),
            "calendar_market_cap": tv_row["calendar_market_cap"] or (nq or {}).get("calendar_market_cap"),
            "sources": sources,
            "tv_date": d_str,
            "nasdaq_date": nq["earnings_date"] if nq else None,
        }

    # 2. Add Nasdaq entries not already in merged, rejecting those contradicted by TradingView
    for sym, nq in nasdaq_by_sym.items():
        if sym in merged:
            continue
        d_str = nq["earnings_date"]
        if d_str not in valid_dates:
            continue
        tv_real_date = tv_lookup.get(sym)
        if tv_real_date:
            try:
                d1 = datetime.strptime(d_str, "%Y-%m-%d").date()
                d2 = datetime.strptime(tv_real_date, "%Y-%m-%d").date()
                if abs((d2 - d1).days) > 2:
                    rejected_stale.append(
                        {
                            "ticker": sym,
                            "claimed_date": d_str,
                            "actual_date": tv_real_date,
                            "reason": f"Nasdaq listed {d_str}, but TradingView shows {tv_real_date}",
                        }
                    )
                    continue
            except ValueError:
                pass
        merged[sym] = {
            **nq,
            "days_before_earnings": valid_dates[d_str],
            "sources": ["Nasdaq"],
            "tv_date": tv_real_date,
            "nasdaq_date": d_str,
        }

    unique_rows = sorted(merged.values(), key=lambda x: (x["earnings_date"], x["ticker"]))
    audit = {
        "ny_today": today_ny.strftime("%Y-%m-%d"),
        "window_dates": [d for d, _ in dates_to_fetch],
        "tv_count": len(tv_map),
        "nasdaq_count": len(nasdaq_by_sym),
        "merged_candidates": len(unique_rows),
        "rejected_stale": rejected_stale,
    }
    return unique_rows, audit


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
    """Fetch OHLCV, technical indicators, float/ownership, financial background, and Yahoo date verification."""
    cache_key = f"ticker_raw:{ticker}"
    raw_cached = _cache_get(cache_key)

    if raw_cached is None:
        try:
            yf_symbol = ticker.replace(".", "-")
            tk = yf.Ticker(yf_symbol)
            hist = tk.history(period="2y", interval="1d", auto_adjust=False)
            if hist is None or hist.empty or len(hist) < 20:
                return None

            raw_info = {}
            try:
                raw_info = tk.info or {}
            except Exception:
                raw_info = {}
            info_keys = (
                "exchange", "shortName", "longName", "sector", "industry",
                "floatShares", "sharesOutstanding", "heldPercentInstitutions",
                "shortPercentOfFloat", "marketCap", "trailingPE", "forwardPE",
                "revenueGrowth", "earningsGrowth", "grossMargins", "profitMargins", "operatingMargins",
                "debtToEquity", "freeCashflow", "totalCash", "totalDebt",
                "targetMeanPrice", "recommendationKey",
            )
            info = {k: raw_info.get(k) for k in info_keys if k in raw_info}

            past_earnings: List[Dict[str, Any]] = []
            past_dates_only: List[str] = []
            yf_all_earnings_rows: List[Dict[str, Any]] = []
            try:
                ed_df = tk.get_earnings_dates(limit=12)
                if ed_df is not None and not ed_df.empty:
                    now_ts = pd.Timestamp.now(tz=NY_TZ)
                    for dt_idx, erow in ed_df.iterrows():
                        dt_ny = dt_idx.tz_convert(NY_TZ) if dt_idx.tzinfo else dt_idx.tz_localize(NY_TZ)
                        dt_str = dt_ny.strftime("%Y-%m-%d")
                        hr = dt_ny.hour
                        yf_timing = _timing_from_ny_hour(hr)
                        yf_all_earnings_rows.append(
                            {
                                "date": dt_str,
                                "timing": yf_timing,
                                "reported": bool(pd.notna(erow.get("Reported EPS"))),
                            }
                        )
                        if pd.notna(erow.get("Reported EPS")) or dt_ny < now_ts:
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
                "yf_all_earnings_rows": yf_all_earnings_rows,
            }
            _cache_set(cache_key, raw_cached, ttl_seconds=900)
        except Exception as exc:
            logger.debug("Error enriching %s: %s", ticker, exc)
            return None

    hist = raw_cached["hist"]
    info = raw_cached["info"]
    past_earnings = raw_cached["past_earnings"]
    past_dates_only = raw_cached["past_dates_only"]
    yf_all_rows = raw_cached.get("yf_all_earnings_rows", [])

    raw_exch = (info.get("exchange") or (base_item or {}).get("exchange") or "").upper()
    exchange = EXCHANGE_MAP.get(raw_exch, raw_exch or "US")

    # Reconcile earnings_date & timing against Yahoo Finance ONLY for matching dates
    target_date_str = (base_item or {}).get("earnings_date")
    sources = list((base_item or {}).get("sources") or [])
    timing = (base_item or {}).get("report_timing") or "TBD"

    if target_date_str and yf_all_rows:
        target_d = datetime.strptime(target_date_str, "%Y-%m-%d").date()
        matched_yf = None
        nearest_upcoming_yf = None
        today_ny_d = ny_today()

        for yrow in yf_all_rows:
            yd = datetime.strptime(yrow["date"], "%Y-%m-%d").date()
            if abs((yd - target_d).days) <= 2:
                matched_yf = yrow
                break
            if not yrow["reported"] and yd >= today_ny_d - timedelta(days=1):
                if nearest_upcoming_yf is None or yrow["date"] < nearest_upcoming_yf["date"]:
                    nearest_upcoming_yf = yrow

        if matched_yf:
            if "YF" not in sources:
                sources.append("YF")
            if timing == "TBD" and matched_yf["timing"] != "TBD":
                timing = matched_yf["timing"]
        elif len(sources) == 1 and nearest_upcoming_yf is not None:
            # Single-source entry contradicted by Yahoo's upcoming schedule (e.g. USAU TV 11-27 vs YF 12-10, DRVN TV 11-27 vs YF 11-30)
            yf_d = datetime.strptime(nearest_upcoming_yf["date"], "%Y-%m-%d").date()
            if abs((yf_d - target_d).days) > 2:
                return {
                    "_rejected": True,
                    "ticker": ticker,
                    "claimed_date": target_date_str,
                    "actual_date": nearest_upcoming_yf["date"],
                    "reason": f"{sources[0]} listed {target_date_str}, but Yahoo Finance shows {nearest_upcoming_yf['date']}",
                }

    tech = compute_all_indicators(
        hist,
        past_earnings_dates=past_dates_only,
        rel_vol_threshold=rel_vol_threshold,
    )
    if not tech:
        return None

    moves_by_date = {m["date"]: m["move_pct"] for m in tech.get("earnings_moves_history", [])}
    past_earnings_enriched = []
    beats_count = 0
    beat_samples = 0
    surprises_list: List[float] = []
    for pe in past_earnings[:8]:
        item = dict(pe)
        item["price_move_pct"] = moves_by_date.get(pe["date"])
        past_earnings_enriched.append(item)
        if pe.get("reported_eps") is not None and pe.get("eps_estimate") is not None:
            beat_samples += 1
            if pe["reported_eps"] > pe["eps_estimate"]:
                beats_count += 1
        if pe.get("surprise_pct") is not None:
            surprises_list.append(float(pe["surprise_pct"]))

    beat_rate_pct = round((beats_count / beat_samples) * 100.0, 1) if beat_samples else None
    avg_surprise_pct = round(sum(surprises_list) / len(surprises_list), 2) if surprises_list else None
    rev_g_pct = _safe_float(info.get("revenueGrowth"), 100.0, 2)
    earn_g_pct = _safe_float(info.get("earningsGrowth"), 100.0, 2)
    gross_m_pct = _safe_float(info.get("grossMargins"), 100.0, 2)
    op_m_pct = _safe_float(info.get("operatingMargins"), 100.0, 2)
    fcf_val = info.get("freeCashflow")
    cash_val = info.get("totalCash") or 0
    debt_val = info.get("totalDebt") or 0

    fin_score = 50.0
    if rev_g_pct is not None:
        fin_score += 15.0 if rev_g_pct >= 15.0 else (8.0 if rev_g_pct >= 5.0 else (-12.0 if rev_g_pct < 0 else 0.0))
    if op_m_pct is not None:
        fin_score += 10.0 if op_m_pct >= 15.0 else (-10.0 if op_m_pct < 0 else 2.0)
    if fcf_val is not None:
        fin_score += 10.0 if fcf_val > 0 else -8.0
    if cash_val and cash_val > debt_val:
        fin_score += 7.0
    if beat_rate_pct is not None:
        fin_score += 10.0 if beat_rate_pct >= 75.0 else (4.0 if beat_rate_pct >= 50.0 else -8.0)
    fin_score = round(max(0.0, min(100.0, fin_score)), 1)

    if fin_score >= 78.0 and (beat_rate_pct or 0) >= 65.0:
        beat_outlook = "High Beat Odds"
    elif fin_score >= 60.0:
        beat_outlook = "Constructive"
    else:
        beat_outlook = "Cautious Risk"

    fin_parts: List[str] = []
    if rev_g_pct is not None:
        fin_parts.append(f"Revenue {rev_g_pct:+.1f}% YoY")
    if op_m_pct is not None:
        fin_parts.append(f"Op Margin {op_m_pct:.1f}%")
    if fcf_val is not None:
        fin_parts.append("Positive Free Cash Flow" if fcf_val > 0 else "Negative Free Cash Flow")
    if beat_rate_pct is not None:
        fin_parts.append(f"Beat EPS {beats_count}/{beat_samples} qtrs ({beat_rate_pct:.0f}%)")
    fin_opinion = f"{beat_outlook}: " + (", ".join(fin_parts) if fin_parts else "Financial statement history incomplete.")

    float_shares_raw = info.get("floatShares") or info.get("sharesOutstanding")
    shares_float_m = round(float(float_shares_raw) / 1_000_000.0, 2) if float_shares_raw else None

    inst_own = _safe_float(info.get("heldPercentInstitutions"), mult=100.0, decimals=2)
    short_float = _safe_float(info.get("shortPercentOfFloat"), mult=100.0, decimals=2)

    market_cap = info.get("marketCap") or (base_item.get("calendar_market_cap") if base_item else None)

    days_before = (base_item or {}).get("days_before_earnings")
    if days_before is None and target_date_str:
        days_before = trading_days_between(ny_today(), datetime.strptime(target_date_str, "%Y-%m-%d").date())

    result: Dict[str, Any] = {
        "ticker": ticker,
        "company_name": info.get("shortName") or info.get("longName") or (base_item or {}).get("company_name") or ticker,
        "exchange": exchange,
        "sector": info.get("sector") or "N/A",
        "industry": info.get("industry") or "N/A",
        "earnings_date": target_date_str,
        "days_before_earnings": days_before if days_before is not None else 0,
        "report_timing": timing,
        "date_sources": sources,
        "verified_sources": len(sources),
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
        "vol_2d_vs_prior3d": tech.get("vol_2d_vs_prior3d"),
        "max_pre2d_vs_prior3d": tech.get("max_pre2d_vs_prior3d"),
        "up_vol_surge": tech.get("up_vol_surge"),
        "volatility_weekly": tech["volatility_weekly"],
        "ema_200": tech["ema_200"],
        "above_ema_200": tech["above_ema_200"],
        "shares_float": shares_float_m,
        "inst_ownership": inst_own,
        "short_float": short_float,
        "perf_others_score": tech["perf_others_score"],
        "perf_others_total": tech["perf_others_total"],
        # Background financial metrics & pre-earnings statement verdict
        "market_cap": market_cap,
        "pe_ratio": _safe_float(info.get("trailingPE"), 1.0, 2),
        "forward_pe": _safe_float(info.get("forwardPE"), 1.0, 2),
        "revenue_growth": rev_g_pct,
        "earnings_growth": earn_g_pct,
        "gross_margin": gross_m_pct,
        "profit_margin": _safe_float(info.get("profitMargins"), 100.0, 2),
        "operating_margin": op_m_pct,
        "fin_score": fin_score,
        "beat_rate_pct": beat_rate_pct,
        "avg_eps_surprise_pct": avg_surprise_pct,
        "beat_outlook": beat_outlook,
        "fin_opinion": fin_opinion,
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
        try:
            from .bullish_patterns import analyze_bullish_dataframe
            b_res = analyze_bullish_dataframe(hist, lookback_days=5, symbol=ticker)
            if not b_res.get("error"):
                result["bullish_analysis"] = {
                    "verdict": b_res["verdict"],
                    "confluence_score": b_res["confluence_score"],
                    "active_count": b_res["active_count"],
                    "top_signal": b_res["top_signal"],
                    "active_signals": b_res["active_signals"][:8],
                    "trade_plan": b_res["trade_plan"],
                    "markers": b_res["markers"],
                }
        except Exception:
            pass

    return result


def scan_upcoming_earnings_with_audit(
    lookahead_days: int = 7,
    rel_vol_threshold: float = 1.0,
    allowed_exchanges: Optional[List[str]] = None,
    max_candidates: int = 240,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Fetch 3-source verified US earnings calendar and enrich each candidate concurrently."""
    calendar_rows, audit = fetch_upcoming_calendar(lookahead_trading_days=lookahead_days, include_today=True)
    calendar_rows.sort(
        key=lambda r: (
            r.get("days_before_earnings", 99),
            -len(r.get("sources") or []),
            -(r.get("calendar_market_cap") or 0.0),
        )
    )
    candidates = calendar_rows[:max_candidates]
    ex_set = {e.upper() for e in (allowed_exchanges or ["NYSE", "NASDAQ", "AMEX"])}

    enriched_list: List[Dict[str, Any]] = []
    rejected_yf: List[Dict[str, str]] = []

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(enrich_ticker, row["ticker"], row, rel_vol_threshold, False)
            for row in candidates
        ]
        for fut in as_completed(futures):
            try:
                res = fut.result()
                if not res:
                    continue
                if res.get("_rejected"):
                    rejected_yf.append(res)
                    continue
                if ex_set and res.get("exchange") not in ex_set and res.get("exchange") not in US_ALLOWED_EXCHANGES:
                    continue
                enriched_list.append(res)
            except Exception:
                continue

    enriched_list.sort(key=lambda x: (x.get("earnings_date") or "9999-99-99", x.get("ticker") or ""))
    all_rejected = list(audit.get("rejected_stale") or []) + rejected_yf
    audit["rejected_stale"] = all_rejected
    audit["rejected_stale_count"] = len(all_rejected)
    audit["enriched_count"] = len(enriched_list)
    audit["verified_multi_source_count"] = sum(1 for x in enriched_list if (x.get("verified_sources") or 0) >= 2)
    return enriched_list, audit


def scan_upcoming_earnings(
    lookahead_days: int = 7,
    rel_vol_threshold: float = 1.0,
    allowed_exchanges: Optional[List[str]] = None,
    max_candidates: int = 240,
) -> List[Dict[str, Any]]:
    items, _ = scan_upcoming_earnings_with_audit(
        lookahead_days=lookahead_days,
        rel_vol_threshold=rel_vol_threshold,
        allowed_exchanges=allowed_exchanges,
        max_candidates=max_candidates,
    )
    return items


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

        latest_price = round(float(closes[-1]), 2)
        current_ret = round(((latest_price / price_at_scan) - 1.0) * 100.0, 2)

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
