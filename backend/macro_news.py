"""Real-time S&P 500 (SPX500), Treasury Yield, VIX & Economic News Macro Analyzer.

Provides live macro regime classification, plain-English economic news synthesis,
and per-stock macro fit scoring so RecommendationAgent can suggest Long trades
backed by current market direction and economic headlines.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import yfinance as yf

from .market_data import NY_TZ

logger = logging.getLogger(__name__)

_MACRO_CACHE_LOCK = threading.Lock()
_MACRO_CACHE: Optional[Dict[str, Any]] = None
_MACRO_CACHE_AT: float = 0.0
_MACRO_TTL_SEC = 900  # 15 minutes

_POSITIVE_MACRO_WORDS = {
    "rally", "rallies", "gain", "gains", "surge", "surges", "record", "high",
    "cooling", "cools", "easing", "cut", "cuts", "dovish", "beat", "beats",
    "strong", "resilient", "growth", "optimism", "rebound", "bull", "bullish",
    "stimulus", "expansion", "upgrade", "soft landing", "disinflation", "hiring",
}

_NEGATIVE_MACRO_WORDS = {
    "selloff", "plunge", "plunges", "drop", "drops", "slump", "recession",
    "hotter", "spike", "spikes", "hawkish", "hike", "hikes", "inflation",
    "tariff", "tariffs", "layoffs", "downturn", "warning", "deficit", "crisis",
    "fear", "fears", "bear", "bearish", "default", "stagflation", "slowdown",
}


def _safe_float(val: Any) -> Optional[float]:
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 2)
    except Exception:
        return None


def _extract_news_items(sym: str, max_items: int = 4) -> List[Dict[str, Any]]:
    """Read yfinance news gracefully across legacy and nested content schemas."""
    items: List[Dict[str, Any]] = []
    try:
        raw = yf.Ticker(sym).news or []
    except Exception:
        return items

    for entry in raw[: max_items * 3]:
        if not isinstance(entry, dict):
            continue
        content = entry.get("content") if isinstance(entry.get("content"), dict) else entry
        title = (content.get("title") or entry.get("title") or "").strip()
        if not title:
            continue
        t_low = title.lower()
        if any(skip in t_low for skip in ("year-old", "retire", "social security", "lottery", "in cds", "savings account", "credit card")):
            continue

        provider = content.get("provider")
        if isinstance(provider, dict):
            source = provider.get("displayName") or "Market Wire"
        else:
            source = str(entry.get("publisher") or content.get("publisher") or "Market Wire")

        canon = content.get("canonicalUrl")
        if isinstance(canon, dict):
            link = canon.get("url") or ""
        else:
            link = str(entry.get("link") or content.get("link") or "")

        pub_str = ""
        pub_raw = content.get("pubDate") or entry.get("providerPublishTime")
        if isinstance(pub_raw, (int, float)):
            try:
                pub_str = datetime.fromtimestamp(float(pub_raw), tz=NY_TZ).strftime("%b %d %H:%M")
            except Exception:
                pub_str = ""
        elif isinstance(pub_raw, str) and pub_raw:
            pub_str = pub_raw[:16].replace("T", " ")

        items.append({"title": title, "source": source, "link": link, "published": pub_str})
        if len(items) >= max_items:
            break
    return items


def _classify_headline(title: str) -> Tuple[str, str, int]:
    """Return (topic_label, sentiment_label, score -2..+2) for one news headline."""
    low = title.lower()
    if any(k in low for k in ("fed", "fomc", "powell", "rate", "rates", "yield", "treasury")):
        topic = "Fed & Rates"
    elif any(k in low for k in ("cpi", "ppi", "inflation", "pce", "prices")):
        topic = "Inflation"
    elif any(k in low for k in ("jobs", "payroll", "unemployment", "labor", "claims", "gdp", "pmi", "retail")):
        topic = "Jobs & Economy"
    elif any(k in low for k in ("tariff", "trade", "china", "oil", "opec", "war", "geopolit")):
        topic = "Policy & Global"
    else:
        topic = "Market & Earnings"

    pos_hits = sum(1 for w in _POSITIVE_MACRO_WORDS if w in low)
    neg_hits = sum(1 for w in _NEGATIVE_MACRO_WORDS if w in low)
    net = pos_hits - neg_hits
    if net > 0:
        return topic, "Supportive", min(2, net)
    if net < 0:
        return topic, "Cautious", max(-2, net)
    return topic, "Neutral", 0


def fetch_macro_environment(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch live S&P 500 (SPX500) trend, VIX, 10Y yield, and economic news digest."""
    global _MACRO_CACHE, _MACRO_CACHE_AT
    now = time.time()
    with _MACRO_CACHE_LOCK:
        if not force_refresh and _MACRO_CACHE is not None and (now - _MACRO_CACHE_AT) < _MACRO_TTL_SEC:
            return _MACRO_CACHE

    spx_price = None
    spx_1d_pct = 0.0
    spx_5d_pct = 0.0
    spx_1m_pct = 0.0
    spx_above_50 = None
    spx_above_200 = None
    spx_trend_label = "Balanced / Range"
    spx_spark: List[float] = []

    for sym in ("^GSPC", "SPY"):
        try:
            hist = yf.Ticker(sym).history(period="1y", interval="1d", auto_adjust=True)
            if hist is not None and not hist.empty and len(hist) >= 25:
                closes = hist["Close"].dropna()
                cur = float(closes.iloc[-1])
                prev1 = float(closes.iloc[-2]) if len(closes) >= 2 else cur
                prev5 = float(closes.iloc[-6]) if len(closes) >= 6 else prev1
                prev21 = float(closes.iloc[-22]) if len(closes) >= 22 else float(closes.iloc[0])
                sma50 = float(closes.tail(50).mean())
                sma200 = float(closes.tail(200).mean()) if len(closes) >= 120 else sma50

                spx_price = round(cur * (10.0 if sym == "SPY" and cur < 1000 else 1.0), 2)
                spx_1d_pct = round(((cur - prev1) / prev1) * 100.0, 2) if prev1 else 0.0
                spx_5d_pct = round(((cur - prev5) / prev5) * 100.0, 2) if prev5 else 0.0
                spx_1m_pct = round(((cur - prev21) / prev21) * 100.0, 2) if prev21 else 0.0
                spx_above_50 = bool(cur >= sma50)
                spx_above_200 = bool(cur >= sma200)
                spx_spark = [round(float(x), 2) for x in closes.tail(20).tolist()]

                if spx_above_50 and spx_above_200:
                    spx_trend_label = "Healthy Uptrend (Above 50 & 200-Day Averages)"
                elif spx_above_200 and not spx_above_50:
                    spx_trend_label = "Pullback Inside Long-Term Uptrend"
                elif spx_above_50:
                    spx_trend_label = "Short-Term Recovery"
                else:
                    spx_trend_label = "Defensive Downtrend (Below Key Averages)"
                break
        except Exception as exc:
            logger.debug("SPX fetch attempt failed for %s: %s", sym, exc)

    vix_level = None
    vix_mood = "Calm"
    try:
        v_hist = yf.Ticker("^VIX").history(period="5d", interval="1d")
        if v_hist is not None and not v_hist.empty:
            vix_level = _safe_float(v_hist["Close"].dropna().iloc[-1])
            if vix_level is not None:
                if vix_level < 16.0:
                    vix_mood = "Calm & Steady"
                elif vix_level < 22.0:
                    vix_mood = "Normal Volatility"
                elif vix_level < 28.0:
                    vix_mood = "Elevated Caution"
                else:
                    vix_mood = "High Fear / Volatile"
    except Exception:
        pass

    tnx_yield = None
    tnx_5d_bps = 0.0
    try:
        t_hist = yf.Ticker("^TNX").history(period="1mo", interval="1d")
        if t_hist is not None and not t_hist.empty:
            t_close = t_hist["Close"].dropna()
            tnx_yield = _safe_float(t_close.iloc[-1])
            prev_t = _safe_float(t_close.iloc[-6] if len(t_close) >= 6 else t_close.iloc[0])
            if tnx_yield is not None and prev_t is not None:
                tnx_5d_bps = round((tnx_yield - prev_t) * 100.0, 1)
    except Exception:
        pass

    # Aggregate unique macro headlines
    seen_titles: set[str] = set()
    headlines: List[Dict[str, Any]] = []
    news_score_sum = 0
    for feed_sym in ("^GSPC", "SPY", "TLT", "QQQ"):
        for item in _extract_news_items(feed_sym, max_items=3):
            key = item["title"].lower()
            if key in seen_titles:
                continue
            seen_titles.add(key)
            topic, sent_lbl, sc = _classify_headline(item["title"])
            news_score_sum += sc
            headlines.append(
                {
                    "title": item["title"],
                    "source": item["source"],
                    "published": item["published"],
                    "link": item["link"],
                    "topic": topic,
                    "sentiment": sent_lbl,
                    "score": sc,
                }
            )
            if len(headlines) >= 6:
                break
        if len(headlines) >= 6:
            break

    # Compute overall macro score (0..100) combining SPX trend + VIX + 10Y direction + news tone
    macro_score = 52.0
    if spx_above_200:
        macro_score += 14.0
    elif spx_above_200 is False:
        macro_score -= 12.0
    if spx_above_50:
        macro_score += 10.0
    if spx_5d_pct >= 0.4:
        macro_score += 6.0
    elif spx_5d_pct <= -1.5:
        macro_score -= 8.0
    if vix_level is not None:
        if vix_level < 17.0:
            macro_score += 8.0
        elif vix_level > 25.0:
            macro_score -= 10.0
    if tnx_5d_bps < -4.0:
        macro_score += 5.0
    elif tnx_5d_bps > 15.0:
        macro_score -= 6.0
    macro_score += max(-10.0, min(10.0, news_score_sum * 2.5))
    macro_score = round(max(10.0, min(95.0, macro_score)), 1)

    if macro_score >= 68.0:
        regime = "Risk-On Bullish"
        preferred_style = "Growth Leaders, Tech & Strong Trend Breakouts"
    elif macro_score >= 54.0:
        regime = "Constructive Selective"
        preferred_style = "Quality Compounders & Pullbacks Near Support"
    elif macro_score >= 42.0:
        regime = "Mixed / Cautious"
        preferred_style = "Undervalued Cash-Flow Stocks & Tight Risk Control"
    else:
        regime = "Defensive Risk-Off"
        preferred_style = "Defensive Healthcare, Staples & Deep Fair-Value Discounts"

    spx_dir_word = "gained" if spx_5d_pct >= 0 else "pulled back"
    vix_word = f"with market fear {vix_mood.lower()} (VIX {vix_level:.1f})" if vix_level is not None else ""
    rate_word = (
        "Easing Treasury yields give growth valuations extra breathing room."
        if tnx_5d_bps < -3.0
        else "Rising yields favor profitable companies with strong free cash flow."
        if tnx_5d_bps > 8.0
        else "Steady Treasury yields keep institutional risk appetite balanced."
    )
    top_news_phrase = f" Headline focus: \"{headlines[0]['title'][:95]}\"." if headlines else ""
    plain_summary = (
        f"The S&P 500 ({spx_price:,.0f} pts) {spx_dir_word} {abs(spx_5d_pct):.1f}% over the past week "
        f"({spx_1d_pct:+.2f}% today) in a {spx_trend_label.lower()} {vix_word}. "
        f"{rate_word}{top_news_phrase}"
    ).replace("  ", " ").strip()

    payload = {
        "regime": regime,
        "macro_score": macro_score,
        "preferred_style": preferred_style,
        "plain_summary": plain_summary,
        "spx": {
            "price": spx_price,
            "change_1d_pct": spx_1d_pct,
            "change_5d_pct": spx_5d_pct,
            "change_1m_pct": spx_1m_pct,
            "above_sma50": spx_above_50,
            "above_sma200": spx_above_200,
            "trend_label": spx_trend_label,
            "spark": spx_spark,
        },
        "vix": {"level": vix_level, "mood": vix_mood},
        "treasury_10y": {"yield_pct": tnx_yield, "change_5d_bps": tnx_5d_bps},
        "headlines": headlines,
        "updated_at": datetime.now(NY_TZ).strftime("%Y-%m-%d %H:%M EST"),
    }

    with _MACRO_CACHE_LOCK:
        _MACRO_CACHE = payload
        _MACRO_CACHE_AT = time.time()
    return payload


def score_stock_macro_fit(
    symbol: str,
    sector: str = "",
    above_sma200: Optional[bool] = None,
    perf_quarter: Optional[float] = None,
    upside_pct: Optional[float] = None,
    nd_ebitda: Optional[float] = None,
    macro_env: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Score how cleanly a Long trade on `symbol` fits the current SPX500 & economic news cycle."""
    macro = macro_env or fetch_macro_environment()
    regime = macro.get("regime", "Constructive Selective")
    spx_5d = float((macro.get("spx") or {}).get("change_5d_pct") or 0.0)
    tnx_bps = float((macro.get("treasury_10y") or {}).get("change_5d_bps") or 0.0)
    sec_low = (sector or "").lower()

    score = float(macro.get("macro_score") or 55.0)
    reasons: List[str] = []

    if above_sma200:
        score += 10.0
        reasons.append("trades cleanly above its 200-day trend alongside the S&P 500")
    elif above_sma200 is False:
        score -= 8.0

    # Relative strength vs S&P 500 move
    if perf_quarter is not None and perf_quarter > 5.0:
        score += 8.0
        reasons.append(f"shows {perf_quarter:+.1f}% quarterly strength")

    # Rate sensitivity & balance sheet discipline against Treasury yields / news
    is_defensive = any(k in sec_low for k in ("health", "consumer defensive", "utilities", "financial", "energy"))
    is_growth = any(k in sec_low for k in ("tech", "semiconductor", "communication", "consumer cyclical"))
    if tnx_bps > 8.0 or "Defensive" in regime or "Mixed" in regime:
        if is_defensive:
            score += 8.0
            reasons.append("provides defensive stability amid cautious economic headlines")
        if nd_ebitda is not None and nd_ebitda < 1.5:
            score += 6.0
            reasons.append("carries low debt so higher interest rates do not hurt profits")
        elif is_growth and (upside_pct is None or upside_pct < 15.0):
            score -= 6.0
    else:
        if is_growth:
            score += 8.0
            reasons.append("benefits from steady rates and Risk-On S&P 500 leadership")

    if upside_pct is not None and upside_pct >= 12.0:
        score += 7.0
        reasons.append(f"offers {upside_pct:+.1f}% fair-value upside margin")

    # Quick company-specific headline pulse
    co_news = _extract_news_items(symbol, max_items=2)
    co_headline = co_news[0]["title"] if co_news else None
    if co_headline:
        _, co_sent, co_sc = _classify_headline(co_headline)
        score += co_sc * 3.0

    fit_score = round(max(15.0, min(98.0, score)), 1)
    spx_note = (
        f"S&P 500 is constructive ({spx_5d:+.1f}% 5d)" if spx_5d >= -0.5 else f"S&P 500 pulled back ({spx_5d:+.1f}% 5d) making quality selection essential"
    )
    tail_note = "; ".join(reasons[:2]) if reasons else "matches the current macro balance"
    summary = f"{spx_note}, and {symbol} {tail_note}."
    if co_headline:
        summary += f" Latest news: \"{co_headline[:85]}\"."

    return {
        "macro_fit_score": fit_score,
        "regime": regime,
        "summary": summary,
        "company_headline": co_headline,
    }
