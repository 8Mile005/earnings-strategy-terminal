"""Multi-Strategy Trade Recommendation Agent with strict 3:1 Reward-to-Risk plans.

Synthesizes every strategy in the terminal:
1. Pre-Earnings / Teacher Strategy (`strategy.py`, `market_data.py`, `agent.py`)
2. Bullish Ideas Lab 67-Pattern Engine (`bullish_patterns.py`)
3. ACF 10-K Fundamental Valuation & Monte Carlo (`acf_analyzer.py`, `acf_data_fetcher.py`)
4. Realized Historical Edge context (`database.py`)
"""

from __future__ import annotations

import gc
import logging
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import acf_analyzer, acf_data_fetcher, bullish_patterns
from .agent import main_agent
from .database import (
    compute_analytics,
    get_settings,
    insert_test5k_trade,
    list_test5k_trades,
)
from .macro_news import fetch_macro_environment, score_stock_macro_fit
from .market_data import NY_TZ, enrich_ticker
from .strategy import evaluate_strategy

logger = logging.getLogger(__name__)

DEFAULT_UNIVERSE = [
    "NVDA",
    "AAPL",
    "MSFT",
    "META",
    "AMZN",
    "GOOGL",
    "LLY",
    "TSM",
    "AVGO",
    "GPI",
    "LAD",
    "ABG",
]

LONG_CORE_UNIVERSE = [
    "AAPL",
    "MSFT",
    "NVDA",
    "AMZN",
    "GOOGL",
    "META",
    "LLY",
    "COST",
    "V",
    "MA",
    "JPM",
    "UNH",
    "AVGO",
    "HD",
    "XOM",
]

_DUAL_CLASS_COMPANY_MAP = {
    "GOOG": "alphabet",
    "GOOGL": "alphabet",
    "BRK.A": "berkshire hathaway",
    "BRK.B": "berkshire hathaway",
    "BRK-A": "berkshire hathaway",
    "BRK-B": "berkshire hathaway",
    "FOXA": "fox",
    "FOX": "fox",
    "NWSA": "news corp",
    "NWS": "news corp",
    "BF.A": "brown forman",
    "BF.B": "brown forman",
    "BF-A": "brown forman",
    "BF-B": "brown forman",
    "UHAL": "u haul",
    "UHAL.B": "u haul",
}


def normalize_company_key(ticker: str, company_name: Optional[str] = None) -> str:
    """Canonical company identifier so dual-class or repeat tickers of one company are treated as ONE company."""
    sym = (ticker or "").strip().upper()
    if sym in _DUAL_CLASS_COMPANY_MAP:
        return _DUAL_CLASS_COMPANY_MAP[sym]

    raw = (company_name or "").strip().lower()
    if raw and raw != sym.lower():
        cleaned = re.sub(r"[^a-z0-9\s]", " ", raw)
        stop_words = {
            "inc", "incorporated", "corp", "corporation", "co", "company",
            "ltd", "limited", "plc", "holdings", "holding", "group",
            "the", "class", "cl", "a", "b", "c", "nv", "sa", "ag", "lp",
        }
        tokens = [w for w in cleaned.split() if w not in stop_words]
        if tokens:
            return " ".join(tokens[:3])

    # Fallback: strip class suffix (.B / -B) from ticker symbol
    base = re.split(r"[.\-]", sym)[0]
    return base.lower()


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _evaluate_non_earnings_technical_score(detail: Dict[str, Any], trend: Dict[str, Any]) -> float:
    """Fallback Teacher technical fitness (0-100) when earnings aren't within 0-7 days."""
    score = 35.0
    price = trend.get("price") or detail.get("price") or 0.0
    sma200 = trend.get("sma200") or detail.get("ema_200")
    sma50 = trend.get("sma50")
    rsi = trend.get("rsi14") if trend.get("rsi14") is not None else detail.get("rsi")
    dmi = detail.get("dmi")
    adx = detail.get("adx")
    perf_q = detail.get("perf_quarter")
    perf_other = detail.get("perf_others_score")

    if sma200 and price > sma200:
        score += 18.0
    if sma50 and price > sma50:
        score += 10.0
    if rsi is not None and 40.0 <= rsi <= 70.0:
        score += 12.0
    elif rsi is not None and 30.0 <= rsi < 40.0:
        score += 6.0
    if dmi is not None and dmi > 0:
        score += 8.0
    if adx is not None and adx >= 20.0:
        score += 7.0
    if perf_q is not None and perf_q > 0:
        score += 5.0
    if perf_other is not None and perf_other >= 4:
        score += 5.0
    return round(_clamp(score, 0.0, 100.0), 1)


def _build_3to1_plan(
    entry_price: float,
    atr14: float,
    swing_low_10: Optional[float],
    swing_low_20: Optional[float],
    ema20: Optional[float],
    sma50: Optional[float],
    blended_fv: Optional[float],
    entry_type: str,
) -> Dict[str, Any]:
    """Build exact Entry, SL (-1R), and TP (+3R) strictly enforcing a 3:1 profit ratio."""
    entry = round(float(entry_price), 2)
    safe_atr = atr14 if atr14 and atr14 > 0 else entry * 0.02

    # Minimum 1.8% risk floor so normal intraday noise doesn't immediately clip SL;
    # Maximum 8.5% cap so 3R Take Profit (+5.4% to +25.5%) remains realistic.
    min_risk = max(0.02, entry * 0.018)
    max_risk = max(min_risk + 0.01, min(entry * 0.085, 2.6 * safe_atr))

    # Candidate structural support stops below entry
    candidates = []
    if swing_low_10 and swing_low_10 < entry:
        candidates.append((swing_low_10 * 0.995, "10-Day Swing Low"))
    if swing_low_20 and swing_low_20 < entry:
        candidates.append((swing_low_20 * 0.995, "20-Day Swing Low"))
    if ema20 and ema20 < entry:
        candidates.append((ema20 - 0.5 * safe_atr, "EMA 20 Support Buffer"))
    if sma50 and sma50 < entry:
        candidates.append((sma50 - 0.4 * safe_atr, "SMA 50 Support Buffer"))

    atr_stop = entry - 2.0 * safe_atr
    chosen_stop = atr_stop
    stop_anchor = "2.0x ATR(14) Swing Stop (2Y Backtest Validated)"

    # Prefer a real structural support stop if it fits cleanly within [min_risk, max_risk]
    for level, label in candidates:
        dist = entry - level
        if min_risk <= dist <= max_risk:
            chosen_stop = level
            stop_anchor = label
            break

    raw_risk = _clamp(entry - chosen_stop, min_risk, max_risk)
    stop_loss = round(entry - raw_risk, 2)
    exact_risk = round(entry - stop_loss, 4)
    if exact_risk <= 0:
        stop_loss = round(entry * 0.98, 2)
        exact_risk = round(entry - stop_loss, 4)

    take_profit = round(entry + 3.0 * exact_risk, 2)
    breakeven_1r = round(entry + 1.0 * exact_risk, 2)
    scale_2r = round(entry + 2.0 * exact_risk, 2)

    risk_pct = round((exact_risk / entry) * 100.0, 2)
    reward_pct = round(((take_profit - entry) / entry) * 100.0, 2)
    rr_ratio = round((take_profit - entry) / exact_risk, 2) if exact_risk > 0 else 3.0

    fv_alignment = None
    if blended_fv and blended_fv > 0:
        fv_diff_pct = round(((blended_fv - take_profit) / take_profit) * 100.0, 1)
        if blended_fv >= take_profit:
            fv_alignment = f"Supported: ACF Fair Value (${blended_fv:.2f}) sits {fv_diff_pct:+.1f}% above +3R TP"
        elif blended_fv >= entry:
            fv_alignment = f"Partial: ACF FV (${blended_fv:.2f}) covers part of +3R move ({fv_diff_pct:+.1f}% vs TP)"
        else:
            fv_alignment = f"Technical Momentum Trade: +3R TP (${take_profit:.2f}) exceeds ACF FV (${blended_fv:.2f})"

    return {
        "entry_type": entry_type,
        "entry": entry,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "risk_per_share": round(exact_risk, 2),
        "reward_per_share": round(take_profit - entry, 2),
        "risk_pct": risk_pct,
        "reward_pct": reward_pct,
        "rr_ratio": rr_ratio,
        "breakeven_1r": breakeven_1r,
        "scale_2r": scale_2r,
        "stop_anchor": stop_anchor,
        "fv_alignment": fv_alignment,
    }


class RecommendationAgent:
    """Autonomous multi-strategy synthesis & 3:1 trade recommendation coordinator."""

    def __init__(self, cache_ttl_sec: int = 900) -> None:
        self.cache_ttl_sec = cache_ttl_sec
        self._lock = threading.Lock()
        self._run_lock = threading.Lock()
        self._is_running: bool = False
        self._cached_scan: Optional[Dict[str, Any]] = None
        self._cached_at: float = 0.0
        self._cached_long_scan: Optional[Dict[str, Any]] = None
        self._cached_long_at: float = 0.0
        self._long_run_lock = threading.Lock()
        self._long_running: bool = False
        self.state: str = "IDLE"
        self.last_duration_sec: Optional[float] = None
        self.last_error: Optional[str] = None

    def _get_cached_earnings_row(self, sym: str, settings: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        for r in main_agent.raw_stocks:
            if r.get("ticker") == sym:
                return evaluate_strategy(dict(r), settings)
        return None

    def _fetch_earnings_strategy(self, sym: str, settings: Dict[str, Any]) -> Dict[str, Any]:
        cached = self._get_cached_earnings_row(sym, settings)
        if cached:
            return cached
        rel_thresh = float(settings.get("rel_vol_good_threshold", 1.0))
        detail = enrich_ticker(sym, base_item=None, rel_vol_threshold=rel_thresh, include_chart=False)
        if not detail:
            return {}
        if detail.get("_rejected"):
            detail = enrich_ticker(sym, base_item=None, rel_vol_threshold=rel_thresh, include_chart=False) or detail
        return evaluate_strategy(detail, settings)

    def _fetch_acf_strategy(self, sym: str, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            ds = acf_data_fetcher.fetch_company_dataset(sym)
            return acf_analyzer.analyze_company(ds, ctx)
        except Exception as exc:
            logger.debug("ACF unavailable for %s: %s", sym, exc)
            return None

    def analyze_symbol(
        self,
        symbol: str,
        entry_mode: str = "market",
        market_ctx: Optional[Dict[str, Any]] = None,
        macro_env: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Analyze one symbol across Earnings + Bullish Ideas Lab + ACF 10-K + SPX500/Economic News."""
        sym = symbol.strip().upper()
        settings = get_settings()
        ctx = market_ctx or acf_data_fetcher.fetch_market_context()
        macro = macro_env or fetch_macro_environment()

        earnings_res: Dict[str, Any] = {}
        bullish_res: Dict[str, Any] = {}
        acf_res: Optional[Dict[str, Any]] = None

        with ThreadPoolExecutor(max_workers=3) as ex:
            f_earn = ex.submit(self._fetch_earnings_strategy, sym, settings)
            f_bull = ex.submit(bullish_patterns.analyze_bullish_symbol, sym, 5)
            f_acf = ex.submit(self._fetch_acf_strategy, sym, ctx)
            try:
                earnings_res = f_earn.result() or {}
            except Exception as exc:
                logger.debug("Earnings fetch error for %s: %s", sym, exc)
            try:
                bullish_res = f_bull.result() or {}
            except Exception as exc:
                logger.debug("Bullish fetch error for %s: %s", sym, exc)
            try:
                acf_res = f_acf.result()
            except Exception:
                acf_res = None

        if bullish_res.get("error") and not earnings_res.get("price") and not acf_res:
            return {"symbol": sym, "error": f"Could not load market data for {sym}."}

        # Determine unified reference price & OHLCV support levels
        b_trend = bullish_res.get("trend") or {}
        b_plan = bullish_res.get("trade_plan") or {}
        candles = bullish_res.get("candles") or []
        live_price = (
            b_trend.get("price")
            or (acf_res or {}).get("live_price")
            or earnings_res.get("price")
            or 0.0
        )
        if not live_price or live_price <= 0:
            return {"symbol": sym, "error": f"No live price available for {sym}."}

        # 1. Score Pre-Earnings / Teacher Strategy (0-100)
        days_before = earnings_res.get("days_before_earnings")
        has_upcoming_earnings = (
            bool(earnings_res.get("earnings_date"))
            and days_before is not None
            and 0 <= int(days_before) <= 7
        )
        t_score = earnings_res.get("strategy_score") or 0
        t_max = earnings_res.get("strategy_max_score") or 11
        t_status = earnings_res.get("strategy_status") or "N/A"
        if has_upcoming_earnings and t_max > 0:
            earn_pct = (t_score / t_max) * 85.0 + (15.0 if t_status == "PASS" else (5.0 if t_status == "WATCHLIST" else 0.0))
            earn_pct = round(_clamp(earn_pct, 0.0, 100.0), 1)
            earn_bullish = t_status == "PASS" or earn_pct >= 62.0
            earn_mode_label = f"Earnings Catalyst ({days_before}d · {earnings_res.get('report_timing') or 'TBD'})"
        else:
            earn_pct = _evaluate_non_earnings_technical_score(earnings_res, b_trend)
            earn_bullish = earn_pct >= 62.0
            earn_mode_label = "Teacher Technical Rules (No 0-7d Earnings)"

        # 2. Score Bullish Ideas Lab (0-100)
        bull_available = not bullish_res.get("error") and bool(b_trend)
        bull_pct = float(bullish_res.get("confluence_score") or 0.0)
        top_sig = bullish_res.get("top_signal")
        bull_bullish = bull_pct >= 55.0 or (bool(top_sig) and (top_sig.get("winrate_20d") or 0) >= 54.0 and bool(b_trend.get("above_sma200")))

        # 3. Score ACF 10-K Fundamental Engine (0-100)
        acf_available = acf_res is not None and not acf_res.get("error")
        acf_pct = float((acf_res or {}).get("score") or 0.0)
        acf_sig = str((acf_res or {}).get("signal") or "")
        acf_fv = ((acf_res or {}).get("valuation") or {}).get("blended_fv")
        acf_upside = ((acf_res or {}).get("valuation") or {}).get("upside")
        acf_mc_prob = ((acf_res or {}).get("monte_carlo") or {}).get("prob_undervalued")
        acf_avoid = "AVOID" in acf_sig.upper()
        acf_effective = min(acf_pct, 42.0) if acf_avoid else acf_pct
        acf_bullish = acf_available and (not acf_avoid) and (
            acf_pct >= 60.0 or (acf_upside is not None and acf_upside > 0.12 and acf_pct >= 50.0)
        )

        # Weighted Composite Conviction Score
        if has_upcoming_earnings and acf_available:
            composite = 0.32 * earn_pct + 0.36 * bull_pct + 0.32 * acf_effective
        elif has_upcoming_earnings and not acf_available:
            composite = 0.48 * earn_pct + 0.52 * bull_pct if bull_available else earn_pct
        elif acf_available and bull_available:
            composite = 0.20 * earn_pct + 0.42 * bull_pct + 0.38 * acf_effective
        elif acf_available:
            composite = 0.35 * earn_pct + 0.65 * acf_effective
        else:
            composite = 0.35 * earn_pct + 0.65 * bull_pct
        composite = round(_clamp(composite, 0.0, 100.0), 1)

        # Alignment Count across active strategy engines
        engines_bullish = []
        if earn_bullish:
            engines_bullish.append("Earnings/Tech")
        if bull_available and bull_bullish:
            engines_bullish.append("Bullish Lab")
        if acf_available and acf_bullish:
            engines_bullish.append("ACF 10-K")
        total_engines = 1 + (1 if bull_available else 0) + (1 if acf_available else 0)
        aligned_count = len(engines_bullish)

        # Final Verdict
        if composite >= 70.0 and aligned_count >= 2:
            action = "STRONG BUY"
        elif composite >= 56.0 and (aligned_count >= 2 or composite >= 66.0):
            action = "BUY"
        elif composite >= 44.0:
            action = "WATCH"
        else:
            action = "AVOID"

        # Structural Levels & Exact 3:1 Trade Plans
        atr14 = float(b_plan.get("atr14") or (live_price * 0.02))
        ema20 = b_trend.get("ema20")
        sma50 = b_trend.get("sma50") or ((acf_res or {}).get("technicals") or {}).get("sma50")
        swing_low_10 = min((c["low"] for c in candles[-10:]), default=None) if candles else None
        swing_low_20 = min((c["low"] for c in candles[-20:]), default=None) if candles else None

        market_plan = _build_3to1_plan(
            entry_price=live_price,
            atr14=atr14,
            swing_low_10=swing_low_10,
            swing_low_20=swing_low_20,
            ema20=ema20,
            sma50=sma50,
            blended_fv=acf_fv,
            entry_type="Market / Trigger Entry",
        )

        # Pullback limit entry near EMA20 if price is stretched > 0.6 ATR above EMA20
        if ema20 and live_price > ema20 + 0.6 * atr14:
            pullback_px = max(ema20, live_price - 0.55 * atr14)
        else:
            pullback_px = max(0.01, live_price - 0.35 * atr14)
        pullback_plan = _build_3to1_plan(
            entry_price=pullback_px,
            atr14=atr14,
            swing_low_10=swing_low_10,
            swing_low_20=swing_low_20,
            ema20=ema20,
            sma50=sma50,
            blended_fv=acf_fv,
            entry_type="Pullback Limit Entry (EMA20 Zone)",
        )

        # Choose active recommended plan according to entry_mode or stretch condition
        use_pullback = entry_mode == "pullback" or (
            entry_mode == "auto" and ema20 is not None and live_price > ema20 + 1.8 * atr14
        )
        active_plan = pullback_plan if use_pullback else market_plan

        # Rationale bullets citing every engine
        rationale: List[str] = []
        if has_upcoming_earnings:
            rationale.append(
                f"Earnings Strategy: {t_status} ({t_score}/{t_max}) · Reporting {earnings_res.get('earnings_date')} ({earnings_res.get('report_timing') or 'TBD'}, {days_before}d)."
            )
        else:
            rationale.append(
                f"Teacher Trend Check: {earn_pct}/100 ({'Above' if (b_trend.get('above_sma200') or False) else 'Below'} 200-SMA, RSI14 {b_trend.get('rsi14') or earnings_res.get('rsi') or '—'})."
            )
        if bull_available:
            if top_sig:
                rationale.append(
                    f"Bullish Ideas Lab: {bullish_res.get('verdict')} ({bull_pct:.0f}/100) · {bullish_res.get('active_count', 0)} active signals led by {top_sig['pattern']} ({top_sig['winrate_20d']}% 20d Win Rate, PF {top_sig['pf_20d']})."
                )
            else:
                rationale.append(
                    f"Bullish Ideas Lab: {bullish_res.get('verdict')} ({bull_pct:.0f}/100) · SuperTrend {'BULL' if b_trend.get('supertrend_bullish') else 'BEAR'}."
                )
        if acf_available and acf_res:
            rationale.append(
                f"ACF 10-K Engine: {acf_res['signal']} ({acf_pct:.1f}/100) · Blended Fair Value ${acf_fv:.2f} ({acf_upside*100:+.1f}% vs live), Monte Carlo P(Undervalued) {acf_mc_prob*100:.1f}%."
            )
        else:
            rationale.append("ACF 10-K Engine: Incomplete SEC 10-K history for auto-DCF (scored on Earnings + Bullish engines).")

        rationale.append(
            f"3:1 Execution Plan: Enter ${active_plan['entry']:.2f}, SL ${active_plan['stop_loss']:.2f} (-{active_plan['risk_pct']:.2f}% via {active_plan['stop_anchor']}), TP ${active_plan['take_profit']:.2f} (+{active_plan['reward_pct']:.2f}% = 3.00:1 R:R)."
        )

        company_name = (
            (acf_res or {}).get("name")
            or earnings_res.get("company_name")
            or sym
        )
        sector_name = str(
            (acf_res or {}).get("sector")
            or earnings_res.get("sector")
            or ""
        )
        nd_ebitda = ((acf_res or {}).get("lo3") or {}).get("nd_ebitda") if acf_available else None
        macro_fit = score_stock_macro_fit(
            symbol=sym,
            sector=sector_name,
            above_sma200=b_trend.get("above_sma200") if b_trend else None,
            perf_quarter=earnings_res.get("perf_quarter"),
            upside_pct=round(acf_upside * 100.0, 1) if acf_upside is not None else None,
            nd_ebitda=nd_ebitda,
            macro_env=macro,
        )
        rationale.append(f"SPX500 & Economic News: {macro_fit['summary']}")

        # Verified 2-Year Backtest Mix-Up Setup Classification (PF 1.47 V2 / PF 1.35 V1 / 61.2% WR Ignition)
        rsi_val = b_trend.get("rsi14") or earnings_res.get("rsi") or 50.0
        above_200 = bool(b_trend.get("above_sma200") or earnings_res.get("above_ema_200"))
        above_50 = bool(sma50 and live_price > sma50)
        vol_2_3 = earnings_res.get("vol_2d_vs_prior3d") or b_trend.get("rel_vol_ratio") or 1.0
        verified_mixup = None
        if earnings_res.get("ignition_status") == "IGNITION":
            verified_mixup = "Earnings Ignition (Up-Vol + Financial Quality · 61.2% 2Y WR)"
        elif above_200 and above_50 and ema20 and live_price > ema20 and 50.0 <= rsi_val <= 68.0 and vol_2_3 >= 1.2:
            verified_mixup = "V2 Vol-Squeeze Momentum Breakout (2Y PF 1.47 · +2.85%/trade)"
        elif above_200 and ema20 and sma50 and ema20 > sma50 and 38.0 <= rsi_val <= 56.0:
            verified_mixup = "V1 EMA20/SMA50 Pullback Bounce (2Y PF 1.35 · +1.71%/trade)"

        if verified_mixup:
            rationale.append(f"2-Year Proven Mix-Up Signal: {verified_mixup}.")

        long_why_taken = (
            f"Macro & S&P 500: {macro_fit['summary']} "
            f"Fundamental Check: {rationale[2] if len(rationale) > 2 else 'Technical momentum backed'}. "
            f"Technical & Pattern Setup: {rationale[1] if len(rationale) > 1 else rationale[0]} "
            f"{f'Backtested Trigger: {verified_mixup}. ' if verified_mixup else ''}"
            f"Plan: Long entry at ${active_plan['entry']:.2f}, protective stop at ${active_plan['stop_loss']:.2f} (-{active_plan['risk_pct']:.1f}%), targeting ${active_plan['take_profit']:.2f} (+{active_plan['reward_pct']:.1f}% = 3:1 reward)."
        )

        return {
            "symbol": sym,
            "name": company_name,
            "sector": sector_name,
            "company_key": normalize_company_key(sym, company_name),
            "live_price": round(float(live_price), 2),
            "action": action,
            "composite_score": composite,
            "aligned_count": aligned_count,
            "total_engines": total_engines,
            "aligned_engines": engines_bullish,
            "verified_mixup_signal": verified_mixup,
            "macro": macro_fit,
            "why_taken": long_why_taken,
            "trade_plan": active_plan,
            "market_plan": market_plan,
            "pullback_plan": pullback_plan,
            "rationale": rationale,
            "strategies": {
                "earnings": {
                    "score_pct": earn_pct,
                    "mode_label": earn_mode_label,
                    "has_upcoming_earnings": has_upcoming_earnings,
                    "status": t_status,
                    "raw_score": f"{t_score}/{t_max}" if t_max else "—",
                    "earnings_date": earnings_res.get("earnings_date"),
                    "days_before": days_before,
                    "timing": earnings_res.get("report_timing"),
                    "rsi": b_trend.get("rsi14") or earnings_res.get("rsi"),
                    "rel_vol": b_trend.get("rel_vol_ratio") or earnings_res.get("rel_vol_ratio"),
                    "above_200": b_trend.get("above_sma200") if b_trend else None,
                    "bullish": earn_bullish,
                },
                "bullish": {
                    "available": bull_available,
                    "score_pct": round(bull_pct, 1),
                    "verdict": bullish_res.get("verdict", "N/A"),
                    "active_count": bullish_res.get("active_count", 0),
                    "top_pattern": top_sig["pattern"] if top_sig else None,
                    "winrate_20d": top_sig["winrate_20d"] if top_sig else None,
                    "avg_ret_20d": top_sig["avg_ret_20d"] if top_sig else None,
                    "pf_20d": top_sig["pf_20d"] if top_sig else None,
                    "supertrend_bullish": b_trend.get("supertrend_bullish"),
                    "ema20": ema20,
                    "sma50": sma50,
                    "sma200": b_trend.get("sma200"),
                    "atr14": round(atr14, 2),
                    "bullish": bull_bullish,
                },
                "acf": {
                    "available": acf_available,
                    "score_pct": round(acf_pct, 1) if acf_available else None,
                    "signal": (acf_res or {}).get("signal") if acf_available else "No 10-K Coverage",
                    "blended_fv": acf_fv,
                    "upside_pct": round(acf_upside * 100.0, 1) if acf_upside is not None else None,
                    "mc_prob_pct": round(acf_mc_prob * 100.0, 1) if acf_mc_prob is not None else None,
                    "wacc_pct": round((((acf_res or {}).get("lo3") or {}).get("wacc") or 0.0) * 100.0, 2) if acf_available else None,
                    "nd_ebitda": ((acf_res or {}).get("lo3") or {}).get("nd_ebitda") if acf_available else None,
                    "trend_state": ((acf_res or {}).get("technicals") or {}).get("trend_state") if acf_available else None,
                    "bullish": acf_bullish,
                },
            },
            "analyzed_at": datetime.now(NY_TZ).strftime("%Y-%m-%d %H:%M:%S EST"),
        }

    def _build_candidate_universe(self, custom_tickers: Optional[List[str]] = None) -> List[str]:
        if custom_tickers:
            seen: List[str] = []
            for t in custom_tickers:
                s = t.strip().upper()
                if s and s not in seen:
                    seen.append(s)
            return seen[:16]

        settings = get_settings()
        candidates: List[str] = []
        # Include live Today / 1D PASS & top WATCHLIST setups from MainMarketAgent
        try:
            evaluated = main_agent.get_evaluated_stocks(settings)
            pass_rows = [
                r for r in evaluated
                if r.get("strategy_status") == "PASS" and (r.get("days_before_earnings") or 99) <= 2
            ]
            watch_rows = [
                r for r in evaluated
                if r.get("strategy_status") == "WATCHLIST" and (r.get("days_before_earnings") or 99) <= 2
            ]
            for r in pass_rows[:5] + watch_rows[:3]:
                sym = (r.get("ticker") or "").upper()
                if sym and sym not in candidates:
                    candidates.append(sym)
        except Exception:
            pass

        for sym in DEFAULT_UNIVERSE:
            if sym not in candidates:
                candidates.append(sym)
            if len(candidates) >= 14:
                break
        return candidates

    def run_basket_recommendations(
        self,
        force_refresh: bool = False,
        custom_tickers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Run or return cached multi-strategy recommendations across top candidates."""
        now = time.time()
        with self._lock:
            if (
                not force_refresh
                and not custom_tickers
                and self._cached_scan is not None
                and (now - self._cached_at) < self.cache_ttl_sec
            ):
                return self._cached_scan

        self.state = "SCANNING"
        self.last_error = None
        t0 = time.perf_counter()
        try:
            universe = self._build_candidate_universe(custom_tickers)
            ctx = acf_data_fetcher.fetch_market_context()
            macro_env = fetch_macro_environment(force_refresh=force_refresh)
            rows: List[Dict[str, Any]] = []
            seen_companies: set[str] = set()

            with ThreadPoolExecutor(max_workers=2) as ex:
                futs = {ex.submit(self.analyze_symbol, sym, "market", ctx, macro_env): sym for sym in universe}
                for fut in as_completed(futs):
                    try:
                        res = fut.result()
                        if not res.get("error"):
                            ck = res.get("company_key") or normalize_company_key(res["symbol"], res.get("name"))
                            if ck not in seen_companies:
                                seen_companies.add(ck)
                                rows.append(res)
                    except Exception as exc:
                        logger.debug("Recommendation candidate failed (%s): %s", futs[fut], exc)
            gc.collect()

            verdict_rank = {"STRONG BUY": 4, "BUY": 3, "WATCH": 2, "AVOID": 1}
            rows.sort(
                key=lambda r: (
                    verdict_rank.get(r["action"], 0),
                    r["aligned_count"],
                    r["composite_score"],
                ),
                reverse=True,
            )

            analytics = compute_analytics()
            strong_buys = sum(1 for r in rows if r["action"] == "STRONG BUY")
            buys = sum(1 for r in rows if r["action"] == "BUY")
            watches = sum(1 for r in rows if r["action"] == "WATCH")

            self.last_duration_sec = round(time.perf_counter() - t0, 2)
            self.state = "READY"
            payload = {
                "agent": {
                    "name": "RecommendationAgent",
                    "state": self.state,
                    "rr_target": "3:1",
                    "engines": ["Earnings Strategy", "Bullish Ideas Lab (67)", "ACF 10-K Valuation", "SPX500 & Economic News"],
                    "last_duration_sec": self.last_duration_sec,
                    "scanned_at": datetime.now(NY_TZ).strftime("%Y-%m-%d %H:%M:%S EST"),
                },
                "macro_env": macro_env,
                "summary": {
                    "scanned_count": len(rows),
                    "strong_buy_count": strong_buys,
                    "buy_count": buys,
                    "watch_count": watches,
                    "top_pick": rows[0] if rows else None,
                    "historical_pass_eval": (analytics.get("totals") or {}).get("evaluated_pre", 0),
                },
                "recommendations": rows,
            }
            if not custom_tickers:
                with self._lock:
                    self._cached_scan = payload
                    self._cached_at = time.time()
            return payload
        except Exception as exc:
            self.state = "ERROR"
            self.last_error = str(exc)
            raise

    @staticmethod
    def _long_trade_score(item: Dict[str, Any]) -> float:
        """Rank a candidate specifically for a Long trade combining fundamentals, trend, and SPX500 macro fit."""
        st = item.get("strategies") or {}
        acf = st.get("acf") or {}
        bull = st.get("bullish") or {}
        earn = st.get("earnings") or {}
        macro = item.get("macro") or {}

        comp = float(item.get("composite_score") or 50.0)
        acf_s = float(acf.get("score_pct") or comp)
        upside = float(acf.get("upside_pct") or 0.0)
        macro_s = float(macro.get("macro_fit_score") or 55.0)
        above_200 = bool(bull.get("sma200") and float(item.get("live_price") or 0.0) > float(bull.get("sma200")))

        score = 0.40 * comp + 0.28 * acf_s + 0.22 * macro_s + 0.10 * float(earn.get("score_pct") or 50.0)
        if above_200:
            score += 6.0
        if upside > 10.0:
            score += min(10.0, upside * 0.25)
        elif upside < -25.0:
            score -= 18.0
        if item.get("action") == "AVOID":
            score -= 22.0
        elif item.get("action") in ("STRONG BUY", "BUY"):
            score += 5.0
        return round(_clamp(score, 0.0, 99.0), 1)

    def suggest_long_term_trades(
        self,
        force_refresh: bool = False,
        record_to_journal: bool = True,
        max_picks: int = 5,
    ) -> Dict[str, Any]:
        """Function 2 of Suggesting Agent: SPX500 & Economic-News-driven Long Trade Suggestions + Journal logging."""
        now = time.time()
        with self._lock:
            if (
                not force_refresh
                and not record_to_journal
                and self._cached_long_scan is not None
                and (now - self._cached_long_at) < self.cache_ttl_sec
            ):
                return self._cached_long_scan

        macro_env = fetch_macro_environment(force_refresh=force_refresh)
        ctx = acf_data_fetcher.fetch_market_context()

        # Start with cached basket analyses if fresh, then fill with Long Core compounders (max 14 symbols total)
        by_sym: Dict[str, Dict[str, Any]] = {}
        cached_recs = (self._cached_scan or {}).get("recommendations") or []
        for item in cached_recs:
            if not item.get("error"):
                by_sym[item["symbol"]] = item

        to_analyze: List[str] = []
        pool = list(dict.fromkeys(list(by_sym.keys()) + LONG_CORE_UNIVERSE))[:16]
        for sym in pool:
            if sym not in by_sym or force_refresh:
                to_analyze.append(sym)

        if to_analyze:
            with ThreadPoolExecutor(max_workers=2) as ex:
                futs = {ex.submit(self.analyze_symbol, sym, "auto", ctx, macro_env): sym for sym in to_analyze}
                for fut in as_completed(futs):
                    try:
                        res = fut.result()
                        if not res.get("error"):
                            by_sym[res["symbol"]] = res
                    except Exception as exc:
                        logger.debug("Long suggest analysis failed (%s): %s", futs[fut], exc)
            gc.collect()

        macro_score = float(macro_env.get("macro_score") or 50.0)
        is_risk_off = (macro_env.get("regime") == "Defensive Risk-Off") or (macro_score < 42.0)
        min_long_score = 72.0 if is_risk_off else 58.0

        # Deduplicate strictly: only 1 stock per company, and only LONG bullish/constructive setups
        seen_companies: set[str] = set()
        ranked_longs: List[Dict[str, Any]] = []
        for item in by_sym.values():
            ck = item.get("company_key") or normalize_company_key(item["symbol"], item.get("name"))
            if ck in seen_companies:
                continue
            seen_companies.add(ck)
            long_score = self._long_trade_score(item)
            if item.get("action") == "AVOID" and long_score < min_long_score:
                continue
            if is_risk_off:
                acf_d = (item.get("strategies") or {}).get("acf") or {}
                m_fit = float((item.get("macro") or {}).get("macro_fit_score") or 50.0)
                if long_score < 70.0 and float(acf_d.get("upside_pct") or 0.0) < 12.0 and m_fit < 62.0:
                    continue
            plan = item.get("market_plan") or item.get("trade_plan") or {}
            if not plan or (plan.get("stop_loss") or 0) >= (plan.get("entry") or 0):
                continue

            macro_summary = (item.get("macro") or {}).get("summary") or macro_env["plain_summary"]
            st_acf = (item.get("strategies") or {}).get("acf") or {}
            st_bull = (item.get("strategies") or {}).get("bullish") or {}
            fv_txt = (
                f"Fundamental 10-K Fair Value is ${st_acf['blended_fv']:.2f} ({st_acf.get('upside_pct', 0):+.1f}% potential)."
                if st_acf.get("blended_fv")
                else "Technical & earnings quality momentum is constructive."
            )
            bull_txt = (
                f"Bullish Ideas Lab flagged '{st_bull['top_pattern']}' ({st_bull.get('winrate_20d')}% historical win rate)."
                if st_bull.get("top_pattern")
                else f"Trend confluence stands at {st_bull.get('score_pct', 0):.0f}/100."
            )
            why_taken = (
                f"Macro & S&P 500: {macro_summary} "
                f"Company & Valuation: {fv_txt} {bull_txt} "
                f"Long 3:1 Plan: Buy near ${plan['entry']:.2f} with stop at ${plan['stop_loss']:.2f} (-{plan['risk_pct']:.1f}%) "
                f"targeting ${plan['take_profit']:.2f} (+{plan['reward_pct']:.1f}%)."
            )

            ranked_longs.append(
                {
                    **item,
                    "long_score": long_score,
                    "why_taken": why_taken,
                    "macro_context": macro_env["plain_summary"],
                    "trade_plan": plan,
                }
            )

        ranked_longs.sort(key=lambda x: (x["long_score"], x.get("composite_score") or 0.0), reverse=True)
        eff_max = min(max_picks, 2) if is_risk_off else max_picks
        top_suggestions = ranked_longs[:eff_max]

        newly_logged = 0
        if record_to_journal and top_suggestions:
            existing_suggested = list_test5k_trades(trader_role="SUGGESTED", limit=200)
            open_suggested = [t for t in existing_suggested if t["status"] == "OPEN"]
            used_companies = {normalize_company_key(t["ticker"], t.get("company_name")) for t in existing_suggested}

            for pick in top_suggestions:
                if len(open_suggested) + newly_logged >= max(5, max_picks):
                    break
                ck = pick.get("company_key") or normalize_company_key(pick["symbol"], pick.get("name"))
                if ck in used_companies:
                    continue
                plan = pick["trade_plan"]
                entry = round(float(pick["live_price"]), 2)
                sl = round(float(plan["stop_loss"]), 2)
                risk_ps = max(0.01, round(entry - sl, 4))
                tp = round(entry + 3.0 * risk_ps, 2)
                shares = round(1000.0 / entry, 4)  # $1,000 benchmark slice (10% of $10K reference)
                alloc = round(shares * entry, 2)
                try:
                    insert_test5k_trade(
                        {
                            "ticker": pick["symbol"],
                            "company_name": pick.get("name") or pick["symbol"],
                            "strategy_name": "Macro Long Suggestion",
                            "strategy_detail": f"SPX500 ({macro_env['regime']}) · Score {pick['long_score']}/100",
                            "action_signal": "LONG_SUGGEST",
                            "composite_score": pick["long_score"],
                            "entry_price": entry,
                            "stop_loss": sl,
                            "take_profit": tp,
                            "shares": shares,
                            "allocated_capital": alloc,
                            "risk_amount": round(risk_ps * shares, 2),
                            "target_profit_amount": round((tp - entry) * shares, 2),
                            "rr_ratio": 3.0,
                            "current_price": entry,
                            "trader_role": "SUGGESTED",
                            "side": "LONG",
                            "setup_tag": f"Macro {macro_env['regime']}",
                            "execution_grade": "A" if pick["long_score"] >= 70 else "B",
                            "emotion_tag": "Calm / Planned",
                            "notes": f"SPX500 Macro Fit {(pick.get('macro') or {}).get('macro_fit_score', 60)}/100 · {pick.get('action')}",
                            "why_taken": pick["why_taken"],
                            "macro_context": macro_env["plain_summary"],
                        }
                    )
                    used_companies.add(ck)
                    newly_logged += 1
                except Exception as exc:
                    logger.debug("Skipping SUGGESTED insert for %s: %s", pick["symbol"], exc)

        payload = {
            "agent": "RecommendationAgent · Macro Long Suggester",
            "mode": "LONG_ONLY_3TO1",
            "macro_env": macro_env,
            "macro_gate_active": is_risk_off,
            "macro_gate_note": (
                f"Defensive Risk-Off Capital Guard active (S&P {macro_score:.0f}/100): requiring >=70 score + strong 10-K Fair Value or defensive fit, capped at {eff_max} picks."
                if is_risk_off
                else "Constructive macro regime: full 5-pick long budget unlocked."
            ),
            "suggestions": top_suggestions,
            "all_ranked_count": len(ranked_longs),
            "newly_logged_to_journal": newly_logged,
            "generated_at": datetime.now(NY_TZ).strftime("%Y-%m-%d %H:%M EST"),
        }
        with self._lock:
            self._cached_long_scan = payload
            self._cached_long_at = time.time()
        return payload

    def start_background_long_scan(self, force_refresh: bool = False, record_to_journal: bool = True) -> None:
        with self._long_run_lock:
            if self._long_running:
                return
            self._long_running = True

        def _job() -> None:
            try:
                self.suggest_long_term_trades(force_refresh=force_refresh, record_to_journal=record_to_journal)
            except Exception as exc:
                logger.warning("Background macro long suggestion failed: %s", exc)
            finally:
                with self._long_run_lock:
                    self._long_running = False

        threading.Thread(target=_job, name="RecAgentLongSuggest", daemon=True).start()

    def get_long_suggestions_or_start(self, force_refresh: bool = False, record_to_journal: bool = True) -> Dict[str, Any]:
        now = time.time()
        with self._lock:
            cached = self._cached_long_scan
            fresh = cached is not None and (now - self._cached_long_at) < self.cache_ttl_sec
        if fresh and not force_refresh:
            return {**cached, "warming": False}
        self.start_background_long_scan(force_refresh=force_refresh, record_to_journal=record_to_journal)
        if cached is not None:
            return {**cached, "warming": True}
        return {
            "warming": True,
            "macro_env": fetch_macro_environment(force_refresh=False),
            "suggestions": [],
            "newly_logged_to_journal": 0,
        }

    def start_background_scan(self, force_refresh: bool = False) -> None:
        """Launch a single background 3:1 basket scan without blocking HTTP callers."""
        with self._run_lock:
            if self._is_running:
                return
            self._is_running = True
            self.state = "SCANNING"

        def _job() -> None:
            try:
                self.run_basket_recommendations(force_refresh=force_refresh)
            except Exception as exc:
                logger.warning("Background 3:1 recommendation scan failed: %s", exc)
            finally:
                with self._run_lock:
                    self._is_running = False

        t = threading.Thread(target=_job, name="RecAgentScan", daemon=True)
        t.start()

    def get_cached_or_start(self, force_refresh: bool = False) -> Dict[str, Any]:
        """Fast non-blocking response for HTTP endpoints (prevents Render 502 timeouts)."""
        now = time.time()
        with self._lock:
            cached = self._cached_scan
            fresh = cached is not None and (now - self._cached_at) < self.cache_ttl_sec

        if fresh and not force_refresh:
            return {**cached, "warming": False}

        self.start_background_scan(force_refresh=force_refresh)
        if cached is not None and not force_refresh:
            return {**cached, "warming": True}

        return {
            "warming": True,
            "macro_env": fetch_macro_environment(force_refresh=False),
            "agent": {
                "name": "RecommendationAgent",
                "state": self.state if self.state != "IDLE" else "SCANNING",
                "rr_target": "3:1",
                "engines": ["Earnings Strategy", "Bullish Ideas Lab (67)", "ACF 10-K Valuation", "SPX500 & Economic News"],
                "last_duration_sec": self.last_duration_sec,
                "scanned_at": cached["agent"].get("scanned_at") if cached else None,
            },
            "summary": cached["summary"] if cached else {
                "scanned_count": 0,
                "strong_buy_count": 0,
                "buy_count": 0,
                "watch_count": 0,
                "top_pick": None,
                "historical_pass_eval": 0,
            },
            "recommendations": cached["recommendations"] if cached else [],
        }

    def warm_in_background(self, delay_sec: float = 5.0) -> None:
        """Wait for MainMarketAgent boot scan to finish before warming 3:1 & Macro Long recommendations."""
        def _worker() -> None:
            time.sleep(delay_sec)
            waited = 0.0
            while waited < 150.0 and main_agent.state in ("INITIALIZING", "SCANNING", "UPDATING_OUTCOMES"):
                time.sleep(2.5)
                waited += 2.5
            try:
                self.run_basket_recommendations(force_refresh=False)
                self.suggest_long_term_trades(force_refresh=False, record_to_journal=True, max_picks=5)
            except Exception as exc:
                logger.debug("Background recommendation warm failed: %s", exc)

        t = threading.Thread(target=_worker, name="RecAgentWarmer", daemon=True)
        t.start()


recommendation_agent = RecommendationAgent()
