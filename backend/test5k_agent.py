"""Test 5K Demo Trading Agent: autonomous $5,000 real-market paper portfolio on strict 3:1 R:R.

Reads live signals from every strategy on the website (Pre-Earnings Strategy,
Bullish Ideas Lab 67, ACF 10-K Valuation, and Multi-Strategy Consensus), executes
paper trades at real market prices with exact Entry / SL (-1R) / TP (+3R), labels
every trade with its exact strategy_name, tracks real-market exits via Yahoo Finance
OHLC bars, and persists everything to PostgreSQL / SQLite for strategy benchmarking.
"""

from __future__ import annotations

import gc
import logging
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import yfinance as yf

from .agent import _market_session_label, main_agent
from .alerts import send_push_alert
from .database import (
    close_test5k_trade,
    get_settings,
    get_test5k_account,
    insert_test5k_trade,
    list_test5k_trades,
    reset_test5k_account,
    update_open_test5k_mark_to_market,
    update_test5k_account,
    utc_now_iso,
)
from .macro_news import fetch_macro_environment
from .market_data import NY_TZ, is_us_trading_day, ny_today
from .recommendation_agent import normalize_company_key, recommendation_agent

logger = logging.getLogger(__name__)

STRATEGY_NAMES = [
    "Pre-Earnings Strategy",
    "Earnings Ignition (+20%)",
    "Bullish Ideas Lab",
    "ACF 10-K Valuation",
    "Multi-Strategy Consensus",
    "Macro Long Suggestion",
]


def _classify_primary_strategy(rec: Dict[str, Any]) -> Tuple[str, str]:
    """Determine clean canonical strategy label and detail string for benchmarking."""
    st = rec.get("strategies") or {}
    earn = st.get("earnings") or {}
    bull = st.get("bullish") or {}
    acf = st.get("acf") or {}
    aligned = int(rec.get("aligned_count") or 0)

    has_earn = bool(earn.get("has_upcoming_earnings")) and (earn.get("status") == "PASS" or bool(earn.get("bullish")))
    bull_ok = bool(bull.get("bullish"))
    acf_ok = bool(acf.get("bullish"))

    if has_earn and aligned <= 1:
        return (
            "Pre-Earnings Strategy",
            f"{earn.get('status') or 'PASS'} ({earn.get('raw_score') or '—'}) · {earn.get('earnings_date') or ''}".strip(" ·"),
        )
    if aligned >= 2:
        engines = ", ".join(rec.get("aligned_engines") or ["Multi"])
        return (
            "Multi-Strategy Consensus",
            f"{aligned}/{rec.get('total_engines', 3)} Aligned ({engines})",
        )
    if bull_ok:
        pat = bull.get("top_pattern") or f"Confluence {bull.get('score_pct', 0)}/100"
        wr = f" · {bull['winrate_20d']}% WR" if bull.get("winrate_20d") else ""
        return ("Bullish Ideas Lab", f"{pat}{wr}")
    if acf_ok:
        ups = f" · {acf['upside_pct']:+.1f}% FV" if acf.get("upside_pct") is not None else ""
        return ("ACF 10-K Valuation", f"{acf.get('signal') or 'BUY LONG'}{ups}")
    # Fallback to strongest pillar score
    pairs = [
        ("Pre-Earnings Strategy", float(earn.get("score_pct") or 0.0), earn.get("mode_label") or "Teacher Rules"),
        ("Bullish Ideas Lab", float(bull.get("score_pct") or 0.0), bull.get("top_pattern") or bull.get("verdict") or "Bullish Setup"),
        ("ACF 10-K Valuation", float(acf.get("score_pct") or 0.0) if acf.get("available") else 0.0, acf.get("signal") or "ACF 10-K"),
    ]
    best_name, _, detail = max(pairs, key=lambda x: x[1])
    return (best_name, str(detail))


def _size_3to1_position(
    entry: float,
    stop_loss: float,
    take_profit: float,
    cash_balance: float,
    equity: float,
    risk_pct_per_trade: float,
    max_positions: int = 18,
    max_strategy_budget: Optional[float] = None,
    per_trade_target: Optional[float] = None,
) -> Optional[Dict[str, float]]:
    """Size a 3:1 trade within equal strategy sleeve budget ($3,000 per strategy across 6 strategies = $18K)."""
    if entry <= 0 or stop_loss <= 0 or stop_loss >= entry or cash_balance < 45.0:
        return None
    risk_per_share = round(entry - stop_loss, 4)
    exact_tp = round(entry + 3.0 * risk_per_share, 2)
    target_tp = take_profit if abs((take_profit - entry) / risk_per_share - 3.0) < 0.05 else exact_tp

    slots = max(1, int(max_positions or 18))
    slot_budget = float(per_trade_target) if (per_trade_target and per_trade_target > 0) else (equity / slots)
    cap_by_cash_and_sleeve = cash_balance * 0.99
    if max_strategy_budget is not None:
        if max_strategy_budget < 80.0:
            return None
        cap_by_cash_and_sleeve = min(cap_by_cash_and_sleeve, max_strategy_budget)
    max_cap_usd = min(cap_by_cash_and_sleeve, slot_budget * 1.02)

    target_risk_usd = max(20.0, equity * (risk_pct_per_trade / 100.0))
    risk_capped_usd = (target_risk_usd / risk_per_share) * entry
    target_alloc_usd = min(max_cap_usd, max(slot_budget * 0.85, risk_capped_usd))
    shares = math.floor((target_alloc_usd / entry) * 100.0) / 100.0
    if shares <= 0:
        shares = round(max_cap_usd / entry, 3)
    if shares <= 0:
        return None

    alloc = round(shares * entry, 2)
    if alloc > cap_by_cash_and_sleeve:
        shares = math.floor(((cap_by_cash_and_sleeve * 0.98) / entry) * 100.0) / 100.0
        alloc = round(shares * entry, 2)
    if shares <= 0 or alloc < 40.0:
        return None

    actual_risk = round(shares * (entry - stop_loss), 2)
    actual_tp_profit = round(shares * (target_tp - entry), 2)
    rr = round(actual_tp_profit / max(0.01, actual_risk), 2)
    return {
        "shares": shares,
        "allocated_capital": alloc,
        "risk_amount": actual_risk,
        "target_profit_amount": actual_tp_profit,
        "take_profit": target_tp,
        "rr_ratio": rr,
    }


def _next_us_trading_day(d: date) -> date:
    """Return earliest US trading day strictly after d (enforcing T+1 settlement)."""
    cur = d + timedelta(days=1)
    while not is_us_trading_day(cur):
        cur += timedelta(days=1)
    return cur


def _t1_eligibility(opened_at_iso: str, current_ny_date: Optional[date] = None) -> Tuple[date, date, bool]:
    """Return (opened_ny_date, earliest_exit_date, can_sell_now) under strict T+1 holding rule."""
    try:
        opened_dt = datetime.fromisoformat(opened_at_iso.replace("Z", "+00:00"))
        if opened_dt.tzinfo is None:
            opened_dt = opened_dt.replace(tzinfo=timezone.utc)
    except Exception:
        opened_dt = datetime.now(timezone.utc)
    opened_d = opened_dt.astimezone(NY_TZ).date()
    earliest_exit = _next_us_trading_day(opened_d)
    today_d = current_ny_date or ny_today()
    return opened_d, earliest_exit, (today_d >= earliest_exit)


def _fetch_real_bars_since(ticker: str, opened_at_iso: str) -> Tuple[Optional[float], List[Dict[str, Any]]]:
    """Fetch real Yahoo market live price + exit-eligible OHLC bars strictly from T+1 onward."""
    sym = ticker.strip().upper().replace(".", "-")
    _opened_d, earliest_exit_d, _can_sell = _t1_eligibility(opened_at_iso)

    try:
        tk = yf.Ticker(sym)
        # Use 15m intraday bars over last 1 month so T+1 exit timing checks actual next-day bars accurately
        hist_intraday = tk.history(period="1mo", interval="15m", auto_adjust=False)
        bars: List[Dict[str, Any]] = []
        latest_close: Optional[float] = None

        if hist_intraday is not None and not hist_intraday.empty:
            latest_close = round(float(hist_intraday["Close"].dropna().iloc[-1]), 2)
            for idx, row in hist_intraday.iterrows():
                ts = idx.to_pydatetime()
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=NY_TZ)
                ts_ny = ts.astimezone(NY_TZ)
                # Strict T+1 Rule: never exit on opened date T; only evaluate bars on T+1 or later
                if ts_ny.date() < earliest_exit_d:
                    continue
                bars.append(
                    {
                        "time": ts_ny.strftime("%Y-%m-%d %H:%M EST"),
                        "high": float(row["High"]),
                        "low": float(row["Low"]),
                        "close": float(row["Close"]),
                    }
                )
            if latest_close is not None:
                return latest_close, bars

        # Fallback to daily bars
        hist_d = tk.history(period="1mo", interval="1d", auto_adjust=False)
        if hist_d is not None and not hist_d.empty:
            latest_close = round(float(hist_d["Close"].dropna().iloc[-1]), 2)
            for idx, row in hist_d.iterrows():
                d_val = idx.date()
                if d_val < earliest_exit_d:
                    continue
                bars.append(
                    {
                        "time": d_val.strftime("%Y-%m-%d"),
                        "high": float(row["High"]),
                        "low": float(row["Low"]),
                        "close": float(row["Close"]),
                    }
                )
        return latest_close, bars
    except Exception as exc:
        logger.debug("Test5K bar check failed for %s: %s", sym, exc)
        return None, []


def _market_open_info(now_ny: Optional[datetime] = None) -> Dict[str, Any]:
    """Return US cash equity market open status (09:30-16:00 EST) and next opening bell."""
    now = now_ny or datetime.now(NY_TZ)
    hm = now.hour * 60 + now.minute
    is_trading = is_us_trading_day(now.date())
    is_open = is_trading and (9 * 60 + 30 <= hm < 16 * 60)

    if is_open:
        next_open_dt = now
        secs_to_open = 0
    else:
        if is_trading and hm < 9 * 60 + 30:
            next_d = now.date()
        else:
            next_d = _next_us_trading_day(now.date())
        next_open_dt = datetime(next_d.year, next_d.month, next_d.day, 9, 30, 0, tzinfo=NY_TZ)
        secs_to_open = max(0, int((next_open_dt - now).total_seconds()))

    if not is_trading:
        session = "CLOSED (Weekend/Holiday)"
    elif hm < 4 * 60:
        session = "OVERNIGHT"
    elif hm < 9 * 60 + 30:
        session = "PRE-MARKET"
    elif hm < 16 * 60:
        session = "MARKET OPEN"
    elif hm < 20 * 60:
        session = "AFTER-HOURS"
    else:
        session = "CLOSED"

    return {
        "is_open": is_open,
        "session": session,
        "ny_time": now.strftime("%Y-%m-%d %H:%M:%S EST"),
        "next_open": next_open_dt.strftime("%Y-%m-%d %H:%M EST"),
        "seconds_to_open": secs_to_open,
    }


class Test5KAgent:
    """Autonomous $5,000 Real-Market 3:1 Demo Trader & Strategy Benchmarking Agent."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._is_running: bool = False
        self.state: str = "READY"
        self.cycle_count: int = 0
        self.next_cycle_at: Optional[str] = None
        self.last_action_summary: Optional[str] = None
        self.last_error: Optional[str] = None

    def sync_open_positions(self) -> Dict[str, Any]:
        """Update live mark-to-market, track MFE/MAE, enforce smart BE/trailing stops, and settle exits."""
        open_trades = list_test5k_trades(status="OPEN", limit=100)
        tp_hits = 0
        sl_hits = 0
        be_armed_count = 0
        updated = 0

        if not open_trades:
            return {"checked": 0, "updated": 0, "tp_hits": 0, "sl_hits": 0, "be_armed": 0}

        acc = get_test5k_account()
        exit_profile = (acc.get("exit_profile") or "BREAKEVEN_1_5R").upper()

        def _check_one(tr: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[float], List[Dict[str, Any]]]:
            px, bars = _fetch_real_bars_since(tr["ticker"], tr["opened_at"])
            return tr, px, bars

        with ThreadPoolExecutor(max_workers=2) as ex:
            futs = [ex.submit(_check_one, tr) for tr in open_trades]
            for fut in as_completed(futs):
                tr, latest_close, bars = fut.result()
                entry = float(tr["entry_price"])
                eff_sl = float(tr["stop_loss"])
                tp = float(tr["take_profit"])
                shares = max(1e-6, float(tr.get("shares") or 1.0))
                init_r = float(tr.get("risk_amount") or 0.0) / shares
                if init_r < 0.01:
                    init_r = max(0.01, abs(entry - eff_sl))
                side = (tr.get("side") or "LONG").upper()
                role = (tr.get("trader_role") or "AGENT").upper()
                be_armed = int(tr.get("breakeven_armed") or 0)

                hi_px = max(entry, float(tr.get("highest_price") or entry))
                lo_px = min(entry, float(tr.get("lowest_price") or entry))
                if latest_close and latest_close > 0:
                    hi_px = max(hi_px, latest_close)
                    lo_px = min(lo_px, latest_close)

                closed = False
                for b in bars:
                    hi_px = max(hi_px, float(b["high"]))
                    lo_px = min(lo_px, float(b["low"]))
                    fav_price = (hi_px - entry) if side == "LONG" else (entry - lo_px)
                    adv_price = (entry - lo_px) if side == "LONG" else (hi_px - entry)
                    mfe_r = round(fav_price / init_r, 2)
                    mae_r = round(adv_price / init_r, 2)
                    mfe_pct = round((fav_price / entry) * 100.0, 2) if entry > 0 else 0.0
                    mae_pct = round((adv_price / entry) * 100.0, 2) if entry > 0 else 0.0

                    sl_hit = (b["high"] >= eff_sl) if side == "SHORT" else (b["low"] <= eff_sl)
                    tp_hit = (b["low"] <= tp) if side == "SHORT" else (b["high"] >= tp)
                    if sl_hit:
                        is_protected_profit = (side == "LONG" and eff_sl >= entry) or (side == "SHORT" and eff_sl <= entry)
                        out_status = "CLOSED_TP" if (is_protected_profit and eff_sl != float(tr["stop_loss"])) else "CLOSED_SL"
                        close_res = close_test5k_trade(
                            tr["id"],
                            exit_price=eff_sl,
                            status=out_status,
                            exit_reason=f"Real Market {'Trailing/BE Lock' if out_status == 'CLOSED_TP' else '-1R SL'} @ ${eff_sl:.2f} (Bar {b['time']})",
                        )
                        if out_status == "CLOSED_TP":
                            tp_hits += 1
                        else:
                            sl_hits += 1
                        if role == "AGENT" and close_res:
                            send_push_alert(
                                f"$10K Bot Closed {tr['ticker']} ({out_status})",
                                f"Exit ${eff_sl:.2f} | P&L ${close_res.get('realized_pnl', 0):+.2f} | MFE {mfe_r}R",
                            )
                        closed = True
                        break
                    if tp_hit:
                        close_res = close_test5k_trade(
                            tr["id"],
                            exit_price=tp,
                            status="CLOSED_TP",
                            exit_reason=f"Real Market {'Low' if side == 'SHORT' else 'High'} (${(b['low'] if side == 'SHORT' else b['high']):.2f}) hit +3R TP at {b['time']}",
                        )
                        tp_hits += 1
                        if role == "AGENT" and close_res:
                            send_push_alert(
                                f"$10K Bot Hit +3R Target: {tr['ticker']}",
                                f"TP ${tp:.2f} | Profit +${close_res.get('realized_pnl', 0):.2f} ({close_res.get('r_multiple', 3)}R)",
                            )
                        closed = True
                        break

                    # Smart Stop Progression (AGENT trades obey selected exit_profile)
                    if role == "AGENT" and exit_profile in ("BREAKEVEN_1_5R", "TRAILING_2R"):
                        bar_fav = (float(b["high"]) - entry) if side == "LONG" else (entry - float(b["low"]))
                        bar_r = bar_fav / init_r
                        if bar_r >= 1.5 and not be_armed:
                            eff_sl = round(entry, 2)
                            be_armed = 1
                            be_armed_count += 1
                        if exit_profile == "TRAILING_2R" and bar_r >= 2.0:
                            if side == "LONG":
                                eff_sl = round(max(eff_sl, float(b["high"]) - init_r), 2)
                            else:
                                eff_sl = round(min(eff_sl, float(b["low"]) + init_r), 2)

                if not closed and latest_close is not None and latest_close > 0:
                    fav_price = max(0.0, (hi_px - entry) if side == "LONG" else (entry - lo_px))
                    adv_price = max(0.0, (entry - lo_px) if side == "LONG" else (hi_px - entry))
                    update_open_test5k_mark_to_market(
                        tr["id"],
                        latest_close,
                        highest_price=round(hi_px, 2),
                        lowest_price=round(lo_px, 2),
                        mfe_r=round(fav_price / init_r, 2),
                        mae_r=round(adv_price / init_r, 2),
                        mfe_pct=round((fav_price / entry) * 100.0, 2) if entry > 0 else 0.0,
                        mae_pct=round((adv_price / entry) * 100.0, 2) if entry > 0 else 0.0,
                        new_stop_loss=eff_sl if role == "AGENT" else None,
                        breakeven_armed=be_armed if role == "AGENT" else None,
                    )
                    updated += 1

        return {"checked": len(open_trades), "updated": updated, "tp_hits": tp_hits, "sl_hits": sl_hits, "be_armed": be_armed_count}

    def execute_symbol_demo(
        self,
        symbol: str,
        strategy_override: Optional[str] = None,
        entry_mode: str = "market",
    ) -> Dict[str, Any]:
        """Open a single real-market 3:1 demo trade in the $5K account."""
        sym = symbol.strip().upper()
        all_agent_trades = list_test5k_trades(trader_role="AGENT", limit=500)
        open_trades = [t for t in all_agent_trades if t["status"] == "OPEN"]
        if any(t["ticker"] == sym for t in open_trades):
            raise ValueError(f"{sym} already has an OPEN position in Test 10K.")

        rec = recommendation_agent.analyze_symbol(sym, entry_mode=entry_mode)
        if rec.get("error"):
            raise ValueError(rec["error"])

        target_ck = rec.get("company_key") or normalize_company_key(sym, rec.get("name"))
        dup_company = next(
            (t for t in all_agent_trades if normalize_company_key(t["ticker"], t.get("company_name")) == target_ck),
            None,
        )
        if dup_company:
            raise ValueError(
                f"One-Stock-Per-Company Rule: {rec.get('name') or sym} already has a bot trade ({dup_company['ticker']}). Only 1 stock per company is allowed."
            )

        acc = get_test5k_account()
        cash = float(acc["cash_balance"])
        unrealized = sum(float(t.get("unrealized_pnl") or 0.0) for t in open_trades)
        allocated = sum(float(t.get("allocated_capital") or 0.0) for t in open_trades)
        equity = cash + allocated + unrealized

        plan = rec.get("market_plan") or rec.get("trade_plan")
        entry = float(rec["live_price"])  # Execute strictly at real live market price
        sl = float(plan["stop_loss"])
        tp = float(plan["take_profit"])
        if sl >= entry:
            sl = round(entry * 0.96, 2)
            tp = round(entry + 3.0 * (entry - sl), 2)

        sized = _size_3to1_position(
            entry=entry,
            stop_loss=sl,
            take_profit=tp,
            cash_balance=cash,
            equity=equity,
            risk_pct_per_trade=float(acc.get("risk_pct_per_trade") or 1.0),
            max_positions=int(acc.get("max_positions") or 10),
        )
        if not sized:
            raise ValueError(f"Insufficient available cash (${cash:.2f}) to size {sym}.")

        strat_name, strat_detail = _classify_primary_strategy(rec)
        if strategy_override and strategy_override != "AUTO":
            strat_name = strategy_override

        trade_row = insert_test5k_trade(
            {
                "ticker": sym,
                "company_name": rec.get("name") or sym,
                "strategy_name": strat_name,
                "strategy_detail": strat_detail,
                "action_signal": rec.get("action") or "BUY",
                "composite_score": rec.get("composite_score"),
                "entry_price": entry,
                "stop_loss": sl,
                "take_profit": sized["take_profit"],
                "shares": sized["shares"],
                "allocated_capital": sized["allocated_capital"],
                "risk_amount": sized["risk_amount"],
                "target_profit_amount": sized["target_profit_amount"],
                "rr_ratio": sized["rr_ratio"],
                "current_price": entry,
                "why_taken": rec.get("why_taken"),
                "macro_context": (rec.get("macro") or {}).get("summary"),
            }
        )
        return trade_row

    def _gather_candidates(self) -> List[Tuple[str, Optional[str], Dict[str, Any]]]:
        """Collect quality candidates across ALL 6 equal-$3K strategy sleeves cleanly."""
        candidates: List[Tuple[str, Optional[str], Dict[str, Any]]] = []
        seen_per_strat: Dict[str, set[str]] = {s: set() for s in STRATEGY_NAMES}

        def _add(strat_name: str, rec: Dict[str, Any]) -> None:
            sym = (rec.get("symbol") or "").upper()
            if not sym or rec.get("error"):
                return
            if sym in seen_per_strat.setdefault(strat_name, set()):
                return
            plan = rec.get("market_plan") or rec.get("trade_plan")
            if not plan or float(rec.get("live_price") or 0.0) <= 0:
                return
            candidates.append((strat_name, None, rec))
            seen_per_strat[strat_name].add(sym)

        # 1 & 2. Pre-Earnings PASS & Earnings Ignition (+20%) from live scanner
        try:
            settings = get_settings()
            evaluated = main_agent.get_evaluated_stocks(settings)
            ign_added = 0
            pass_added = 0
            for row in evaluated:
                is_pass = row.get("strategy_status") == "PASS"
                is_ign = row.get("ignition_status") == "IGNITION"
                sym = (row.get("ticker") or "").upper()
                if not sym or (row.get("days_before_earnings") or 99) > 5:
                    continue
                if is_ign and ign_added < 4:
                    rec = recommendation_agent.analyze_symbol(sym, entry_mode="market")
                    if not rec.get("error"):
                        _add("Earnings Ignition (+20%)", rec)
                        ign_added += 1
                if is_pass and pass_added < 4:
                    rec = recommendation_agent.analyze_symbol(sym, entry_mode="market")
                    if not rec.get("error"):
                        _add("Pre-Earnings Strategy", rec)
                        pass_added += 1
                if ign_added >= 4 and pass_added >= 4:
                    break
        except Exception as exc:
            logger.debug("Test18K Pre-Earnings/Ignition candidate gather note: %s", exc)

        # 3, 4, 5. Bullish Ideas Lab, ACF 10-K Valuation, Multi-Strategy Consensus
        basket_recs = (recommendation_agent._cached_scan or {}).get("recommendations")
        if not basket_recs:
            quick_pool = ["ABG", "GPI", "LAD", "AAPL", "META", "NVDA", "MSFT", "AMZN", "GOOGL", "LLY", "TSM", "AVGO", "COST", "UNH"]
            basket_recs = []
            for sym in quick_pool:
                rec = recommendation_agent.analyze_symbol(sym, entry_mode="market")
                if not rec.get("error"):
                    basket_recs.append(rec)
            recommendation_agent.start_background_scan(force_refresh=False)

        for rec in basket_recs:
            st = rec.get("strategies") or {}
            acf = st.get("acf") or {}
            bull = st.get("bullish") or {}
            if acf.get("bullish") or float(acf.get("upside_pct") or 0.0) >= 8.0 or float(acf.get("score_pct") or 0.0) >= 58.0:
                _add("ACF 10-K Valuation", rec)
            if bull.get("bullish") or float(bull.get("score_pct") or 0.0) >= 55.0:
                _add("Bullish Ideas Lab", rec)
            if int(rec.get("aligned_count") or 0) >= 2:
                _add("Multi-Strategy Consensus", rec)

        # 6. Macro Long Suggestion sleeve (always ensure candidates from Suggesting Agent!)
        try:
            long_cached = recommendation_agent._cached_long_scan
            if not long_cached:
                long_cached = recommendation_agent.suggest_long_term_trades(force_refresh=False, record_to_journal=False, max_picks=4)
            for pick in (long_cached or {}).get("suggestions") or []:
                _add("Macro Long Suggestion", pick)
        except Exception as exc:
            logger.debug("Test18K Macro Long candidate gather note: %s", exc)

        # Fallback if Ignition had 0 live reporters today: pick highest-volume momentum from basket
        if not seen_per_strat["Earnings Ignition (+20%)"]:
            for rec in sorted(basket_recs or [], key=lambda r: float(r.get("composite_score") or 0), reverse=True)[:3]:
                _add("Earnings Ignition (+20%)", rec)

        return candidates

    def run_demo_cycle(self, sync_first: bool = True) -> Dict[str, Any]:
        """Execute one autonomous $18K cycle splitting capital equally ($3,000 / strategy across 6 strategies)."""
        with self._lock:
            self._is_running = True
            self.state = "TRADING"
            self.last_error = None
        try:
            sync_res = self.sync_open_positions() if sync_first else {"checked": 0, "updated": 0, "tp_hits": 0, "sl_hits": 0}
            acc = get_test5k_account()
            all_agent_trades = list_test5k_trades(trader_role="AGENT", limit=500)
            open_trades = [t for t in all_agent_trades if t["status"] == "OPEN"]
            starting_bal = float(acc.get("starting_balance") or 18000.0)
            max_pos = max(18, int(acc.get("max_positions") or 18))
            cash = float(acc.get("cash_balance") or 0.0)
            opened_new: List[Dict[str, Any]] = []
            m_info = _market_open_info()

            if not m_info["is_open"]:
                now_str = m_info["ny_time"]
                update_test5k_account(last_cycle_at=now_str)
                self.state = "WAITING_MARKET_OPEN"
                self.last_action_summary = (
                    f"Market {m_info['session']} · Equal $3K×6 sleeves ready for {m_info['next_open']}"
                )
                gc.collect()
                return self.get_dashboard_payload()

            if len(open_trades) < max_pos and cash >= 80.0:
                open_syms = {t["ticker"] for t in open_trades}
                traded_company_keys = {
                    normalize_company_key(t["ticker"], t.get("company_name"))
                    for t in all_agent_trades
                }
                unrealized = sum(float(t.get("unrealized_pnl") or 0.0) for t in open_trades)
                allocated = sum(float(t.get("allocated_capital") or 0.0) for t in open_trades)
                equity = cash + allocated + unrealized

                # Equal budget per strategy sleeve ($18,000 / 6 = $3,000 each; compounds evenly as equity rises)
                num_strats = len(STRATEGY_NAMES)
                sleeve_target = round(max(equity, starting_bal) / num_strats, 2)
                per_trade_slice = round(sleeve_target / 3.0, 2)  # ~$1,000 per trade × 3 slots = $3,000 per strategy
                strat_open_alloc: Dict[str, float] = {s: 0.0 for s in STRATEGY_NAMES}
                for t in open_trades:
                    sn = t.get("strategy_name") or "Multi-Strategy Consensus"
                    strat_open_alloc[sn] = round(strat_open_alloc.get(sn, 0.0) + float(t.get("allocated_capital") or 0.0), 2)

                candidates = self._gather_candidates()
                by_strat: Dict[str, List[Dict[str, Any]]] = {s: [] for s in STRATEGY_NAMES}
                for sname, _det, rec in candidates:
                    by_strat.setdefault(sname, []).append(rec)

                # Iterative fair allocator: always pick whichever strategy currently has the LOWEST open allocation!
                progressed = True
                while progressed and len(open_trades) + len(opened_new) < max_pos and cash >= 80.0:
                    progressed = False
                    # Order strategies from least allocated to most allocated
                    sorted_strats = sorted(STRATEGY_NAMES, key=lambda s: strat_open_alloc.get(s, 0.0))
                    for strat_name in sorted_strats:
                        if len(open_trades) + len(opened_new) >= max_pos or cash < 80.0:
                            break
                        cur_alloc = strat_open_alloc.get(strat_name, 0.0)
                        room_left = round(sleeve_target - cur_alloc, 2)
                        # Strict sleeve cap: never add cash to strategies already >= $3,000 target!
                        if room_left < 80.0:
                            continue
                        pool = by_strat.get(strat_name, [])
                        placed_for_strat = False
                        for rec in pool:
                            sym = rec["symbol"]
                            cand_key = rec.get("company_key") or normalize_company_key(sym, rec.get("name"))
                            if sym in open_syms or cand_key in traded_company_keys:
                                continue
                            plan = rec.get("market_plan") or rec.get("trade_plan")
                            if not plan:
                                continue
                            entry = float(rec["live_price"])
                            sl = float(plan["stop_loss"])
                            tp = float(plan["take_profit"])
                            if sl >= entry:
                                continue
                            sized = _size_3to1_position(
                                entry=entry,
                                stop_loss=sl,
                                take_profit=tp,
                                cash_balance=cash,
                                equity=equity,
                                risk_pct_per_trade=float(acc.get("risk_pct_per_trade") or 1.0),
                                max_positions=max_pos,
                                max_strategy_budget=room_left,
                                per_trade_target=per_trade_slice,
                            )
                            if not sized:
                                continue
                            _, strat_detail = _classify_primary_strategy(rec)
                            try:
                                created = insert_test5k_trade(
                                    {
                                        "ticker": sym,
                                        "company_name": rec.get("name") or sym,
                                        "strategy_name": strat_name,
                                        "strategy_detail": strat_detail,
                                        "action_signal": rec.get("action") or "BUY",
                                        "composite_score": rec.get("composite_score"),
                                        "entry_price": entry,
                                        "stop_loss": sl,
                                        "take_profit": sized["take_profit"],
                                        "shares": sized["shares"],
                                        "allocated_capital": sized["allocated_capital"],
                                        "risk_amount": sized["risk_amount"],
                                        "target_profit_amount": sized["target_profit_amount"],
                                        "rr_ratio": sized["rr_ratio"],
                                        "current_price": entry,
                                        "why_taken": rec.get("why_taken"),
                                        "macro_context": (rec.get("macro") or {}).get("summary"),
                                    }
                                )
                                opened_new.append(created)
                                open_syms.add(sym)
                                traded_company_keys.add(cand_key)
                                cash = round(cash - sized["allocated_capital"], 2)
                                strat_open_alloc[strat_name] = round(cur_alloc + sized["allocated_capital"], 2)
                                progressed = True
                                placed_for_strat = True
                                break
                            except Exception as exc:
                                logger.debug("Skipping %s insert in Test18K: %s", sym, exc)
                        if placed_for_strat:
                            break  # Re-sort strategies so the lowest sleeve always stays next!

            now_str = datetime.now(NY_TZ).strftime("%Y-%m-%d %H:%M:%S EST")
            update_test5k_account(last_cycle_at=now_str)
            if opened_new:
                send_push_alert(
                    f"$18K Bot Opened {len(opened_new)} Equal-Sleeve Trade(s)",
                    ", ".join(f"{t['ticker']} @ ${t['entry_price']} ({t['strategy_name']})" for t in opened_new),
                )
            self.last_action_summary = (
                f"Synced {sync_res['checked']} open · +{sync_res['tp_hits']} TP / -{sync_res['sl_hits']} SL · BE Locked {sync_res.get('be_armed', 0)} · Opened {len(opened_new)}"
            )
            self.state = "READY"
            gc.collect()
            return self.get_dashboard_payload()
        except Exception as exc:
            self.state = "ERROR"
            self.last_error = str(exc)
            raise
        finally:
            with self._lock:
                self._is_running = False

    def close_manual(self, trade_id: int) -> Optional[Dict[str, Any]]:
        """Close an open demo position manually at the current live market price (enforces T+1 rule)."""
        trades = list_test5k_trades(limit=500)
        tr = next((t for t in trades if int(t["id"]) == int(trade_id)), None)
        if not tr or tr["status"] != "OPEN":
            return tr
        opened_d, earliest_d, can_sell = _t1_eligibility(tr["opened_at"])
        if not can_sell:
            raise ValueError(
                f"T+1 Rule: {tr['ticker']} was bought today ({opened_d}). Cannot sell same day — earliest sell date is {earliest_d}."
            )
        px, _ = _fetch_real_bars_since(tr["ticker"], tr["opened_at"])
        exit_px = px if (px and px > 0) else float(tr.get("current_price") or tr["entry_price"])
        return close_test5k_trade(
            trade_id,
            exit_price=exit_px,
            status="CLOSED_MANUAL",
            exit_reason=f"Closed manually at live price (${exit_px:.2f}) under T+1",
        )

    def get_strategy_breakdown(self, trades: List[Dict[str, Any]], sleeve_target: float = 3000.0) -> List[Dict[str, Any]]:
        """Aggregate realized & unrealized performance + equal $3,000 sleeve allocation per strategy."""
        groups: Dict[str, List[Dict[str, Any]]] = {name: [] for name in STRATEGY_NAMES}
        for t in trades:
            sname = t.get("strategy_name") or "Multi-Strategy Consensus"
            groups.setdefault(sname, []).append(t)

        rows: List[Dict[str, Any]] = []
        for sname, items in groups.items():
            open_items = [x for x in items if x["status"] == "OPEN"]
            closed_items = [x for x in items if x["status"] != "OPEN"]
            wins = [x for x in closed_items if (x.get("realized_pnl") or 0) > 0]
            losses = [x for x in closed_items if (x.get("realized_pnl") or 0) <= 0]
            realized_pnl = round(sum(float(x.get("realized_pnl") or 0.0) for x in closed_items), 2)
            unrealized_pnl = round(sum(float(x.get("unrealized_pnl") or 0.0) for x in open_items), 2)
            total_pnl = round(realized_pnl + unrealized_pnl, 2)
            allocated = round(sum(float(x.get("allocated_capital") or 0.0) for x in open_items), 2)
            gross_win = sum(float(x.get("realized_pnl") or 0.0) for x in wins)
            gross_loss = abs(sum(float(x.get("realized_pnl") or 0.0) for x in losses))
            pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (round(gross_win / 100.0, 2) if gross_win > 0 else None)
            win_rate = round((len(wins) / len(closed_items)) * 100.0, 1) if closed_items else None
            r_vals = [float(x["r_multiple"]) for x in closed_items if x.get("r_multiple") is not None]
            avg_r = round(sum(r_vals) / len(r_vals), 2) if r_vals else None
            rem_budget = round(max(0.0, sleeve_target - allocated), 2)

            rows.append(
                {
                    "strategy_name": sname,
                    "trades_count": len(items),
                    "open_count": len(open_items),
                    "closed_count": len(closed_items),
                    "wins": len(wins),
                    "losses": len(losses),
                    "win_rate_pct": win_rate,
                    "realized_pnl": realized_pnl,
                    "unrealized_pnl": unrealized_pnl,
                    "total_pnl": total_pnl,
                    "allocated_capital": allocated,
                    "target_budget": round(sleeve_target, 2),
                    "remaining_budget": rem_budget,
                    "avg_r_multiple": avg_r,
                    "profit_factor": pf,
                }
            )

        rows.sort(
            key=lambda r: (
                r["total_pnl"],
                r["win_rate_pct"] if r["win_rate_pct"] is not None else -1.0,
                r["trades_count"],
            ),
            reverse=True,
        )
        return rows

    def _enrich_t1_fields(self, trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        today_d = ny_today()
        for t in trades:
            opened_d, earliest_d, can_sell = _t1_eligibility(t["opened_at"], current_ny_date=today_d)
            t["opened_ny_date"] = opened_d.strftime("%Y-%m-%d")
            t["earliest_exit_date"] = earliest_d.strftime("%Y-%m-%d")
            t["can_sell_now"] = can_sell
            role = (t.get("trader_role") or "AGENT").upper()
            t["trader_role"] = role
            t["company_key"] = normalize_company_key(t.get("ticker") or "", t.get("company_name"))
            if not (t.get("why_taken") or "").strip():
                sname = t.get("strategy_name") or "Multi-Strategy"
                sdet = t.get("strategy_detail") or "3:1 risk-to-reward setup"
                note = f" Note: {t['notes']}." if t.get("notes") else ""
                if role == "USER":
                    t["why_taken"] = (
                        f"Personal {t.get('side') or 'LONG'} trade using {sname} ({sdet}), entering at ${float(t['entry_price']):.2f} "
                        f"with stop at ${float(t['stop_loss']):.2f} and target at ${float(t['take_profit']):.2f}.{note}"
                    )
                else:
                    t["why_taken"] = (
                        f"Taken under {sname} ({sdet}) for {t.get('company_name') or t['ticker']}. "
                        f"Entered at ${float(t['entry_price']):.2f} with protective stop at ${float(t['stop_loss']):.2f} (-1R) "
                        f"and profit target at ${float(t['take_profit']):.2f} (+3R) under next-day holding rules.{note}"
                    )
        return trades

    def add_user_journal_trade(
        self,
        symbol: str,
        strategy_name: str,
        entry_price: float,
        stop_loss: float,
        take_profit: Optional[float] = None,
        shares: float = 1.0,
        status: str = "OPEN",
        exit_price: Optional[float] = None,
        notes: Optional[str] = None,
        side: str = "LONG",
        setup_tag: Optional[str] = None,
        execution_grade: Optional[str] = None,
        emotion_tag: Optional[str] = None,
        fees: float = 0.0,
        lessons: Optional[str] = None,
        opened_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Log a personal user trade (OPEN or CLOSED, LONG or SHORT) into the Joint Journal."""
        sym = symbol.strip().upper()
        if not sym:
            raise ValueError("Ticker symbol is required.")
        norm_side = (side or "LONG").strip().upper()
        if norm_side not in ("LONG", "SHORT"):
            raise ValueError("Side must be LONG or SHORT.")
        entry = round(float(entry_price), 2)
        sl = round(float(stop_loss), 2)
        if entry <= 0 or sl <= 0:
            raise ValueError("Entry price and Stop Loss must be > $0.")
        if norm_side == "LONG" and sl >= entry:
            raise ValueError("For LONG trades, Stop Loss must be below Entry price.")
        if norm_side == "SHORT" and sl <= entry:
            raise ValueError("For SHORT trades, Stop Loss must be above Entry price.")
        sh = round(float(shares), 4)
        if sh <= 0:
            raise ValueError("Shares must be greater than 0.")
        fee_val = round(max(0.0, float(fees or 0.0)), 2)

        if norm_side == "SHORT":
            risk_ps = round(sl - entry, 4)
            tp = round(float(take_profit), 2) if (take_profit and 0 < float(take_profit) < entry) else round(max(0.01, entry - 3.0 * risk_ps), 2)
            rr = round((entry - tp) / max(0.01, risk_ps), 2)
            tp_amt = round((entry - tp) * sh, 2)
        else:
            risk_ps = round(entry - sl, 4)
            tp = round(float(take_profit), 2) if (take_profit and float(take_profit) > entry) else round(entry + 3.0 * risk_ps, 2)
            rr = round((tp - entry) / max(0.01, risk_ps), 2)
            tp_amt = round((tp - entry) * sh, 2)

        alloc = round(entry * sh, 2)
        risk_amt = round(risk_ps * sh, 2)

        final_status = status.strip().upper()
        ex_px = round(float(exit_price), 2) if exit_price is not None and float(exit_price) > 0 else None
        if final_status == "CLOSED":
            if ex_px is None:
                raise ValueError("Exit price is required when logging a CLOSED trade.")
            if (norm_side == "LONG" and ex_px >= tp) or (norm_side == "SHORT" and ex_px <= tp):
                final_status = "CLOSED_TP"
            elif (norm_side == "LONG" and ex_px <= sl) or (norm_side == "SHORT" and ex_px >= sl):
                final_status = "CLOSED_SL"
            else:
                final_status = "CLOSED_MANUAL"
        else:
            final_status = "OPEN"

        trade_payload: Dict[str, Any] = {
            "ticker": sym,
            "company_name": sym,
            "strategy_name": (strategy_name or "Custom Strategy").strip(),
            "strategy_detail": "Manual Joint Journal Entry",
            "action_signal": f"USER_{norm_side}",
            "composite_score": None,
            "side": norm_side,
            "setup_tag": (setup_tag or "").strip() or None,
            "execution_grade": (execution_grade or "").strip().upper() or None,
            "emotion_tag": (emotion_tag or "").strip() or None,
            "entry_price": entry,
            "stop_loss": sl,
            "take_profit": tp,
            "shares": sh,
            "fees": fee_val,
            "allocated_capital": alloc,
            "risk_amount": risk_amt,
            "target_profit_amount": tp_amt,
            "rr_ratio": rr,
            "current_price": ex_px if final_status != "OPEN" else entry,
            "status": final_status,
            "exit_price": ex_px,
            "exit_reason": f"User logged {norm_side} trade ({notes})" if notes else f"User manual {norm_side} journal entry",
            "trader_role": "USER",
            "notes": (notes or "").strip() or None,
            "lessons": (lessons or "").strip() or None,
        }
        if opened_at and str(opened_at).strip():
            trade_payload["opened_at"] = str(opened_at).strip()

        trade = insert_test5k_trade(trade_payload)
        return self._enrich_t1_fields([trade])[0]

    @staticmethod
    def _bucket_breakdown(trades: List[Dict[str, Any]], field: str) -> List[Dict[str, Any]]:
        """Group cohort trades by a pro review tag (grade, emotion, setup) and compute win rate & net P&L."""
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for t in trades:
            raw = (t.get(field) or "").strip()
            if not raw:
                continue
            groups.setdefault(raw, []).append(t)

        rows: List[Dict[str, Any]] = []
        for tag, items in groups.items():
            closed = [x for x in items if x["status"] != "OPEN"]
            wins = sum(1 for x in closed if (x.get("realized_pnl") or 0.0) > 0)
            losses = len(closed) - wins
            total_pnl = round(
                sum(float(x.get("unrealized_pnl") or 0.0) if x["status"] == "OPEN" else float(x.get("realized_pnl") or 0.0) for x in items),
                2,
            )
            r_vals = [float(x["r_multiple"]) for x in closed if x.get("r_multiple") is not None]
            rows.append(
                {
                    "tag": tag,
                    "trades_count": len(items),
                    "closed_count": len(closed),
                    "wins": wins,
                    "losses": losses,
                    "win_rate_pct": round((wins / len(closed)) * 100.0, 1) if closed else None,
                    "total_pnl": total_pnl,
                    "avg_r": round(sum(r_vals) / len(r_vals), 2) if r_vals else None,
                }
            )
        rows.sort(key=lambda r: (r["total_pnl"], r["trades_count"]), reverse=True)
        return rows

    def _summarize_cohort(self, cohort_trades: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Build pro trader KPIs, drawdown, expectancy, tag breakdowns & chart series for one cohort."""
        open_items = [t for t in cohort_trades if t["status"] == "OPEN"]
        closed_items = [t for t in cohort_trades if t["status"] != "OPEN"]
        realized = round(sum(float(t.get("realized_pnl") or 0.0) for t in closed_items), 2)
        unrealized = round(sum(float(t.get("unrealized_pnl") or 0.0) for t in open_items), 2)
        total_pnl = round(realized + unrealized, 2)
        allocated_open = round(sum(float(t.get("allocated_capital") or 0.0) for t in open_items), 2)
        total_capital_used = round(sum(float(t.get("allocated_capital") or 0.0) for t in cohort_trades), 2)
        total_fees = round(sum(float(t.get("fees") or 0.0) for t in cohort_trades), 2)

        win_trades = [t for t in closed_items if float(t.get("realized_pnl") or 0.0) > 0]
        loss_trades = [t for t in closed_items if float(t.get("realized_pnl") or 0.0) <= 0]
        settled_wins = len(win_trades)
        settled_losses = len(loss_trades)
        win_rate = round((settled_wins / len(closed_items)) * 100.0, 1) if closed_items else None

        gross_win = round(sum(float(t.get("realized_pnl") or 0.0) for t in win_trades), 2)
        gross_loss = round(abs(sum(float(t.get("realized_pnl") or 0.0) for t in loss_trades)), 2)
        profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else None
        expectancy_usd = round(realized / len(closed_items), 2) if closed_items else 0.0

        win_rs = [float(t["r_multiple"]) for t in win_trades if t.get("r_multiple") is not None]
        loss_rs = [float(t["r_multiple"]) for t in loss_trades if t.get("r_multiple") is not None]
        closed_rs = [float(t["r_multiple"]) for t in closed_items if t.get("r_multiple") is not None]
        expectancy_r = round(sum(closed_rs) / len(closed_rs), 2) if closed_rs else 0.0

        avg_win_usd = round(gross_win / settled_wins, 2) if settled_wins else 0.0
        avg_loss_usd = round(gross_loss / settled_losses, 2) if settled_losses else 0.0
        avg_win_r = round(sum(win_rs) / len(win_rs), 2) if win_rs else 0.0
        avg_loss_r = round(sum(loss_rs) / len(loss_rs), 2) if loss_rs else 0.0
        largest_win_usd = round(max((float(t.get("realized_pnl") or 0.0) for t in win_trades), default=0.0), 2)
        largest_loss_usd = round(min((float(t.get("realized_pnl") or 0.0) for t in loss_trades), default=0.0), 2)

        def _trade_r(tr: Dict[str, Any]) -> float:
            if tr["status"] != "OPEN" and tr.get("r_multiple") is not None:
                return float(tr["r_multiple"])
            entry_p = float(tr["entry_price"])
            shares_v = max(1e-6, float(tr.get("shares") or 1.0))
            risk_ps = float(tr.get("risk_amount") or 0.0) / shares_v
            if risk_ps < 0.01:
                sl_p = float(tr["stop_loss"])
                side = (tr.get("side") or "LONG").upper()
                risk_ps = max(0.01, (sl_p - entry_p) if side == "SHORT" else (entry_p - sl_p))
            side = (tr.get("side") or "LONG").upper()
            cur_p = float(tr.get("current_price") or entry_p)
            raw_delta = (entry_p - cur_p) if side == "SHORT" else (cur_p - entry_p)
            return round(raw_delta / risk_ps, 2)

        mfe_vals = [float(t["mfe_r"]) for t in cohort_trades if t.get("mfe_r") is not None]
        mae_vals = [float(t["mae_r"]) for t in cohort_trades if t.get("mae_r") is not None]
        win_mfe_vals = [float(t["mfe_r"]) for t in win_trades if t.get("mfe_r") is not None]
        be_protected_count = sum(1 for t in cohort_trades if int(t.get("breakeven_armed") or 0) == 1)

        r_vals = [_trade_r(t) for t in cohort_trades]
        avg_r = round(sum(r_vals) / len(r_vals), 2) if r_vals else 0.0

        # Chronological per-trade series for charts (Start -> Trade 1 -> Trade 2 ...)
        ordered = sorted(cohort_trades, key=lambda x: x["id"])
        series: List[Dict[str, Any]] = [
            {
                "seq": 0,
                "label": "Start",
                "ticker": "Start",
                "strategy_name": "",
                "side": "",
                "execution_grade": "",
                "status": "BASE",
                "trade_pnl": 0.0,
                "cum_pnl": 0.0,
                "r_val": 0.0,
                "r_cum": 0.0,
            }
        ]
        cum_pnl = 0.0
        r_cum = 0.0
        peak_pnl = 0.0
        max_dd_usd = 0.0
        for idx, t in enumerate(ordered, start=1):
            is_open = t["status"] == "OPEN"
            pnl_val = round(float(t.get("unrealized_pnl") or 0.0) if is_open else float(t.get("realized_pnl") or 0.0), 2)
            r_val = _trade_r(t)
            cum_pnl = round(cum_pnl + pnl_val, 2)
            r_cum = round(r_cum + r_val, 2)
            if cum_pnl > peak_pnl:
                peak_pnl = cum_pnl
            dd = round(peak_pnl - cum_pnl, 2)
            if dd > max_dd_usd:
                max_dd_usd = dd
            series.append(
                {
                    "seq": idx,
                    "label": t["ticker"],
                    "ticker": t["ticker"],
                    "strategy_name": t["strategy_name"],
                    "side": (t.get("side") or "LONG").upper(),
                    "execution_grade": t.get("execution_grade") or "",
                    "status": t["status"],
                    "trade_pnl": pnl_val,
                    "cum_pnl": cum_pnl,
                    "r_val": round(r_val, 2),
                    "r_cum": r_cum,
                }
            )

        dd_base = (total_capital_used if total_capital_used > 0 else 10000.0) + max(0.0, peak_pnl)
        max_dd_pct = round((max_dd_usd / dd_base) * 100.0, 2) if (dd_base > 0 and max_dd_usd > 0) else 0.0

        best_strat = None
        if cohort_trades:
            by_s: Dict[str, float] = {}
            for t in cohort_trades:
                pnl_v = float(t.get("unrealized_pnl") or 0.0) if t["status"] == "OPEN" else float(t.get("realized_pnl") or 0.0)
                by_s[t["strategy_name"]] = by_s.get(t["strategy_name"], 0.0) + pnl_v
            best_strat = max(by_s.items(), key=lambda kv: kv[1])[0]

        return {
            "trades_count": len(cohort_trades),
            "open_count": len(open_items),
            "closed_count": len(closed_items),
            "wins": settled_wins,
            "losses": settled_losses,
            "win_rate_pct": win_rate,
            "realized_pnl": realized,
            "unrealized_pnl": unrealized,
            "total_pnl": total_pnl,
            "allocated_open": allocated_open,
            "total_capital_used": total_capital_used,
            "total_fees": total_fees,
            "return_pct": round((total_pnl / max(1.0, total_capital_used)) * 100.0, 2) if cohort_trades else 0.0,
            "avg_r": avg_r,
            "total_r": round(r_cum, 2),
            "expectancy_usd": expectancy_usd,
            "expectancy_r": expectancy_r,
            "profit_factor": profit_factor,
            "gross_win": gross_win,
            "gross_loss": gross_loss,
            "avg_win_usd": avg_win_usd,
            "avg_loss_usd": avg_loss_usd,
            "avg_win_r": avg_win_r,
            "avg_loss_r": avg_loss_r,
            "largest_win_usd": largest_win_usd,
            "largest_loss_usd": largest_loss_usd,
            "max_drawdown_usd": max_dd_usd,
            "max_drawdown_pct": max_dd_pct,
            "avg_mfe_r": round(sum(mfe_vals) / len(mfe_vals), 2) if mfe_vals else None,
            "avg_mae_r": round(sum(mae_vals) / len(mae_vals), 2) if mae_vals else None,
            "win_avg_mfe_r": round(sum(win_mfe_vals) / len(win_mfe_vals), 2) if win_mfe_vals else None,
            "be_protected_count": be_protected_count,
            "best_strategy": best_strat,
            "grade_breakdown": self._bucket_breakdown(cohort_trades, "execution_grade"),
            "emotion_breakdown": self._bucket_breakdown(cohort_trades, "emotion_tag"),
            "setup_breakdown": self._bucket_breakdown(cohort_trades, "setup_tag"),
            "series": series,
        }

    def get_joint_journal_payload(self) -> Dict[str, Any]:
        """Return 3-diagram comparison analytics (User vs Test 10K Bot vs Macro Long Suggesting Agent)."""
        all_trades = self._enrich_t1_fields(list_test5k_trades(limit=500))
        agent_trades = [t for t in all_trades if t["trader_role"] == "AGENT"]
        user_trades = [t for t in all_trades if t["trader_role"] == "USER"]
        suggested_trades = [t for t in all_trades if t["trader_role"] == "SUGGESTED"]

        user_stats = self._summarize_cohort(user_trades)
        agent_stats = self._summarize_cohort(agent_trades)
        suggested_stats = self._summarize_cohort(suggested_trades)
        acc = get_test5k_account()

        u_pnl = user_stats["total_pnl"]
        a_pnl = agent_stats["total_pnl"]
        s_pnl = suggested_stats["total_pnl"]
        best_val = max(u_pnl, a_pnl, s_pnl)
        if abs(u_pnl - a_pnl) < 0.01 and abs(a_pnl - s_pnl) < 0.01:
            leader = "TIED"
        elif best_val == u_pnl and u_pnl > max(a_pnl, s_pnl):
            leader = "YOU"
        elif best_val == s_pnl and s_pnl > max(u_pnl, a_pnl):
            leader = "MACRO AGENT"
        else:
            leader = "TEST 10K BOT"

        try:
            macro_env = fetch_macro_environment(force_refresh=False)
        except Exception:
            macro_env = None

        return {
            "leader": leader,
            "pnl_diff": round(u_pnl - a_pnl, 2),
            "agent_starting_balance": float(acc.get("starting_balance") or 10000.0),
            "unique_companies_agent": len({t["company_key"] for t in agent_trades}),
            "unique_companies_suggested": len({t["company_key"] for t in suggested_trades}),
            "macro_env": macro_env,
            "user": user_stats,
            "agent": agent_stats,
            "suggested": suggested_stats,
            "trades": all_trades,
        }

    def compute_monthly_growth(self, trades: List[Dict[str, Any]], starting_balance: float = 10000.0) -> List[Dict[str, Any]]:
        """Aggregate monthly portfolio P&L and exact % growth across every challenge month."""
        current_ym = ny_today().strftime("%Y-%m")
        buckets: Dict[str, Dict[str, Any]] = {}

        def _ensure(ym: str) -> Dict[str, Any]:
            if ym not in buckets:
                try:
                    dt = datetime.strptime(ym + "-01", "%Y-%m-%d")
                    lbl = dt.strftime("%b %Y")
                except Exception:
                    lbl = ym
                buckets[ym] = {
                    "month": ym,
                    "label": lbl,
                    "realized_pnl": 0.0,
                    "unrealized_pnl": 0.0,
                    "trades_count": 0,
                    "open_count": 0,
                    "closed_count": 0,
                    "wins": 0,
                    "losses": 0,
                }
            return buckets[ym]

        _ensure(current_ym)
        for t in trades:
            is_open = t["status"] == "OPEN"
            ts = (t.get("opened_at") if is_open else (t.get("closed_at") or t.get("opened_at"))) or ""
            ym = ts[:7] if len(ts) >= 7 and ts[4] == "-" else current_ym
            b = _ensure(ym)
            b["trades_count"] += 1
            if is_open:
                b["open_count"] += 1
                b["unrealized_pnl"] = round(b["unrealized_pnl"] + float(t.get("unrealized_pnl") or 0.0), 2)
            else:
                b["closed_count"] += 1
                rpnl = float(t.get("realized_pnl") or 0.0)
                b["realized_pnl"] = round(b["realized_pnl"] + rpnl, 2)
                if rpnl > 0:
                    b["wins"] += 1
                else:
                    b["losses"] += 1

        monthly_rows: List[Dict[str, Any]] = []
        running_eq = float(starting_balance)
        for ym in sorted(buckets.keys()):
            b = buckets[ym]
            net_pnl = round(b["realized_pnl"] + b["unrealized_pnl"], 2)
            start_eq = round(running_eq, 2)
            end_eq = round(start_eq + net_pnl, 2)
            growth_pct = round((net_pnl / start_eq) * 100.0, 2) if start_eq > 0 else 0.0
            cum_growth_pct = round(((end_eq - starting_balance) / starting_balance) * 100.0, 2) if starting_balance > 0 else 0.0
            win_rate = round((b["wins"] / b["closed_count"]) * 100.0, 1) if b["closed_count"] > 0 else None
            monthly_rows.append(
                {
                    **b,
                    "net_pnl": net_pnl,
                    "starting_equity": start_eq,
                    "ending_equity": end_eq,
                    "growth_pct": growth_pct,
                    "cum_growth_pct": cum_growth_pct,
                    "win_rate_pct": win_rate,
                }
            )
            running_eq += b["realized_pnl"]
        return monthly_rows

    def enrich_history_with_trades(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Tag every archived History DB scan setup with whether Bot/User/Macro traded it or skipped it."""
        all_trades = self._enrich_t1_fields(list_test5k_trades(limit=5000))
        by_ticker: Dict[str, List[Dict[str, Any]]] = {}
        for t in all_trades:
            sym = str(t.get("ticker") or "").upper()
            if sym:
                by_ticker.setdefault(sym, []).append(t)

        role_labels = {"AGENT": "$10K BOT", "USER": "YOU", "SUGGESTED": "MACRO AGENT"}
        out: List[Dict[str, Any]] = []
        for r in records:
            sym = str(r.get("ticker") or "").upper()
            cand_trades = by_ticker.get(sym, [])

            # Prefer trades opened within +-21 days of scan/earnings date, else all trades on ticker
            scan_d = str(r.get("scan_date") or "")[:10]
            earn_d = str(r.get("earnings_date") or "")[:10]
            near_trades: List[Dict[str, Any]] = []
            for t in cand_trades:
                op_d = str(t.get("opened_at") or "")[:10]
                try:
                    d_op = datetime.strptime(op_d, "%Y-%m-%d").date()
                    d_ref = datetime.strptime(earn_d or scan_d, "%Y-%m-%d").date()
                    if abs((d_op - d_ref).days) <= 25:
                        near_trades.append(t)
                except Exception:
                    near_trades.append(t)
            matched = near_trades if near_trades else cand_trades

            manual_taken = bool(r.get("user_taken"))
            was_traded = bool(matched) or manual_taken
            roles_seen = []
            matched_summary = []
            trade_pnl = 0.0
            has_pnl = False
            for m in matched:
                rl = role_labels.get((m.get("trader_role") or "AGENT").upper(), "BOT")
                if rl not in roles_seen:
                    roles_seen.append(rl)
                pnl_val = float(m.get("unrealized_pnl") or 0.0) if m.get("status") == "OPEN" else float(m.get("realized_pnl") or 0.0)
                trade_pnl += pnl_val
                has_pnl = True
                matched_summary.append({
                    "id": m.get("id"),
                    "role": (m.get("trader_role") or "AGENT").upper(),
                    "role_label": rl,
                    "strategy_name": m.get("strategy_name"),
                    "status": m.get("status"),
                    "entry_price": m.get("entry_price"),
                    "exit_price": m.get("exit_price") or m.get("current_price"),
                    "pnl_usd": round(pnl_val, 2),
                    "return_pct": m.get("return_pct"),
                    "r_multiple": m.get("r_multiple"),
                    "opened_at": m.get("opened_at"),
                })

            if manual_taken and "YOU" not in roles_seen:
                roles_seen.append("YOU (Log)")
                if r.get("user_entry_price") and r.get("user_exit_price"):
                    man_ret = ((float(r["user_exit_price"]) - float(r["user_entry_price"])) / float(r["user_entry_price"])) * 100.0
                    has_pnl = True
                    # Do not mix % into $, leave trade_pnl None unless bot/journal dollar amount exists
                    if not matched:
                        trade_pnl = 0.0

            st_lbl = (r.get("strategy_status") or "").upper()
            if was_traded:
                skip_reason = f"Traded by {', '.join(roles_seen)}"
            elif st_lbl != "PASS":
                skip_reason = f"Skipped — {st_lbl or 'FAIL'} (missed filter rules)"
            else:
                skip_reason = "Not Traded — PASS setup skipped (10-slot limit / 1-per-co / session)"

            out.append({
                **r,
                "was_traded": was_traded,
                "traded_by": roles_seen if was_traded else ["NOT TRADED"],
                "matched_trades": matched_summary,
                "trade_pnl_usd": round(trade_pnl, 2) if (matched and has_pnl) else None,
                "skip_reason": skip_reason,
            })
        return out

    def build_monthly_strategy_report(self, month: Optional[str] = None, history_records: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        """Compile end-of-month auto-investing report showing winning strategies, earnings, & traded vs skipped proof."""
        from .database import query_history

        all_trades = self._enrich_t1_fields(list_test5k_trades(limit=5000))
        records = history_records if history_records is not None else self.enrich_history_with_trades(query_history(limit=5000))
        current_ym = ny_today().strftime("%Y-%m")

        def _ym_of_trade(t: Dict[str, Any]) -> str:
            ts = (t.get("opened_at") if t.get("status") == "OPEN" else (t.get("closed_at") or t.get("opened_at"))) or ""
            return ts[:7] if len(ts) >= 7 and ts[4] == "-" else current_ym

        def _ym_of_rec(r: Dict[str, Any]) -> str:
            ts = str(r.get("earnings_date") or r.get("scan_date") or "")
            return ts[:7] if len(ts) >= 7 and ts[4] == "-" else current_ym

        months_set = {current_ym}
        for t in all_trades:
            months_set.add(_ym_of_trade(t))
        for r in records:
            months_set.add(_ym_of_rec(r))
        available_months = sorted(months_set, reverse=True)

        sel_month = (month or current_ym).strip().upper()
        if sel_month != "ALL":
            sel_month = month.strip() if month else current_ym
            if sel_month not in months_set and available_months:
                sel_month = available_months[0]

        filt_trades = all_trades if sel_month == "ALL" else [t for t in all_trades if _ym_of_trade(t) == sel_month]
        filt_records = records if sel_month == "ALL" else [r for r in records if _ym_of_rec(r) == sel_month]

        # Strategy Leaderboard across selected month's trades
        strat_groups: Dict[str, List[Dict[str, Any]]] = {}
        for t in filt_trades:
            role = (t.get("trader_role") or "AGENT").upper()
            sname = t.get("strategy_name") or "Other"
            if role == "USER":
                sname = f"Your Trades ({sname})"
            strat_groups.setdefault(sname, []).append(t)

        leaderboard: List[Dict[str, Any]] = []
        for sname, items in strat_groups.items():
            closed = [t for t in items if t["status"] != "OPEN"]
            open_it = [t for t in items if t["status"] == "OPEN"]
            realized = round(sum(float(t.get("realized_pnl") or 0.0) for t in closed), 2)
            unreal = round(sum(float(t.get("unrealized_pnl") or 0.0) for t in open_it), 2)
            net_pnl = round(realized + unreal, 2)
            alloc_sum = round(sum(float(t.get("allocated_capital") or 0.0) for t in items), 2)
            wins = sum(1 for t in closed if float(t.get("realized_pnl") or 0.0) > 0)
            losses = len(closed) - wins
            wr = round((wins / len(closed)) * 100.0, 1) if closed else None
            gw = sum(float(t.get("realized_pnl") or 0.0) for t in closed if float(t.get("realized_pnl") or 0.0) > 0)
            gl = abs(sum(float(t.get("realized_pnl") or 0.0) for t in closed if float(t.get("realized_pnl") or 0.0) <= 0))
            pf = round(gw / gl, 2) if gl > 0 else (round(gw, 2) if gw > 0 else None)
            mfe_vals = [float(t["mfe_r"]) for t in items if t.get("mfe_r") is not None]
            best_t = max(items, key=lambda t: float(t.get("unrealized_pnl") or 0.0) if t["status"] == "OPEN" else float(t.get("realized_pnl") or 0.0))
            best_t_pnl = round(float(best_t.get("unrealized_pnl") or 0.0) if best_t["status"] == "OPEN" else float(best_t.get("realized_pnl") or 0.0), 2)

            verdict = "Building Data"
            if len(items) >= 1:
                if net_pnl > 0 and (pf is None or pf >= 1.5):
                    verdict = "Strong Edge"
                elif net_pnl > 0:
                    verdict = "Profitable"
                elif net_pnl < 0:
                    verdict = "Needs Review"

            leaderboard.append({
                "strategy_name": sname,
                "trades_count": len(items),
                "open_count": len(open_it),
                "closed_count": len(closed),
                "wins": wins,
                "losses": losses,
                "win_rate_pct": wr,
                "realized_pnl": realized,
                "unrealized_pnl": unreal,
                "total_pnl": net_pnl,
                "allocated_capital": alloc_sum,
                "return_on_allocated_pct": round((net_pnl / alloc_sum) * 100.0, 2) if alloc_sum > 0 else 0.0,
                "profit_factor": pf,
                "avg_mfe_r": round(sum(mfe_vals) / len(mfe_vals), 2) if mfe_vals else None,
                "best_ticker": best_t.get("ticker"),
                "best_ticker_pnl": best_t_pnl,
                "verdict": verdict,
            })

        leaderboard.sort(key=lambda x: (x["total_pnl"], x["trades_count"]), reverse=True)
        top_winner = leaderboard[0] if leaderboard else None

        # Traded vs Skipped Setup Audit across History DB
        traded_recs = [r for r in filt_records if r.get("was_traded")]
        untraded_recs = [r for r in filt_records if not r.get("was_traded")]
        untraded_pass = [r for r in untraded_recs if r.get("strategy_status") == "PASS"]
        untraded_eval = [r for r in untraded_pass if r.get("pre_earnings_return_pct") is not None]
        untraded_wins = sum(1 for r in untraded_eval if float(r["pre_earnings_return_pct"]) > 0)
        untraded_avg_ret = round(sum(float(r["pre_earnings_return_pct"]) for r in untraded_eval) / len(untraded_eval), 2) if untraded_eval else None

        agent_m = [t for t in filt_trades if (t.get("trader_role") or "AGENT").upper() == "AGENT"]
        user_m = [t for t in filt_trades if (t.get("trader_role") or "AGENT").upper() == "USER"]
        sugg_m = [t for t in filt_trades if (t.get("trader_role") or "AGENT").upper() == "SUGGESTED"]
        pnl_sum = lambda arr: round(sum(float(t.get("unrealized_pnl") or 0.0) if t["status"] == "OPEN" else float(t.get("realized_pnl") or 0.0) for t in arr), 2)

        bot_pnl = pnl_sum(agent_m)
        user_pnl = pnl_sum(user_m)
        sugg_pnl = pnl_sum(sugg_m)
        total_month_pnl = round(bot_pnl + user_pnl, 2)
        acc = get_test5k_account()
        start_bal = float(acc.get("starting_balance") or 10000.0)
        bot_growth_pct = round((bot_pnl / start_bal) * 100.0, 2) if start_bal > 0 else 0.0

        # Month-by-month progress timeline (for end-of-month trust tracking across the whole year)
        timeline: List[Dict[str, Any]] = []
        for ym in sorted(available_months):
            m_trades = [t for t in all_trades if _ym_of_trade(t) == ym]
            m_agent = [t for t in m_trades if (t.get("trader_role") or "AGENT").upper() == "AGENT"]
            m_user = [t for t in m_trades if (t.get("trader_role") or "AGENT").upper() == "USER"]
            m_closed = [t for t in m_agent if t["status"] != "OPEN"]
            m_wins = sum(1 for t in m_closed if float(t.get("realized_pnl") or 0.0) > 0)
            by_s: Dict[str, float] = {}
            for t in m_agent:
                sn = t.get("strategy_name") or "Auto"
                pv = float(t.get("unrealized_pnl") or 0.0) if t["status"] == "OPEN" else float(t.get("realized_pnl") or 0.0)
                by_s[sn] = round(by_s.get(sn, 0.0) + pv, 2)
            top_s_name, top_s_val = max(by_s.items(), key=lambda kv: kv[1]) if by_s else ("None Yet", 0.0)
            try:
                ym_lbl = datetime.strptime(ym + "-01", "%Y-%m-%d").strftime("%b %Y")
            except Exception:
                ym_lbl = ym
            timeline.append({
                "month": ym,
                "label": ym_lbl,
                "bot_trades": len(m_agent),
                "user_trades": len(m_user),
                "bot_pnl": pnl_sum(m_agent),
                "user_pnl": pnl_sum(m_user),
                "bot_growth_pct": round((pnl_sum(m_agent) / start_bal) * 100.0, 2) if start_bal > 0 else 0.0,
                "bot_win_rate": round((m_wins / len(m_closed)) * 100.0, 1) if m_closed else None,
                "top_strategy": top_s_name,
                "top_strategy_pnl": top_s_val,
            })

        return {
            "selected_month": sel_month,
            "available_months": available_months,
            "headline": {
                "top_strategy": top_winner["strategy_name"] if top_winner else "No Trades Yet",
                "top_strategy_pnl": top_winner["total_pnl"] if top_winner else 0.0,
                "bot_pnl": bot_pnl,
                "bot_growth_pct": bot_growth_pct,
                "user_pnl": user_pnl,
                "suggested_pnl": sugg_pnl,
                "combined_pnl": total_month_pnl,
                "total_trades": len(filt_trades),
                "total_setups_archived": len(filt_records),
                "traded_setups": len(traded_recs),
                "untraded_setups": len(untraded_recs),
                "untraded_pass_setups": len(untraded_pass),
                "untraded_pass_avg_pre_pct": untraded_avg_ret,
                "untraded_pass_win_rate": round((untraded_wins / len(untraded_eval)) * 100.0, 1) if untraded_eval else None,
            },
            "strategy_leaderboard": leaderboard,
            "monthly_timeline": timeline,
        }

    def get_dashboard_payload(self) -> Dict[str, Any]:
        """Build complete Test 5K Agent account KPIs, strategy analytics, monthly growth, and ledger."""
        acc = get_test5k_account()
        trades = self._enrich_t1_fields(list_test5k_trades(trader_role="AGENT", limit=500))
        open_trades = [t for t in trades if t["status"] == "OPEN"]
        closed_trades = [t for t in trades if t["status"] != "OPEN"]

        starting = float(acc.get("starting_balance") or 18000.0)
        cash = float(acc.get("cash_balance") or 0.0)
        allocated_open = round(sum(float(t.get("allocated_capital") or 0.0) for t in open_trades), 2)
        unrealized = round(sum(float(t.get("unrealized_pnl") or 0.0) for t in open_trades), 2)
        realized = round(sum(float(t.get("realized_pnl") or 0.0) for t in closed_trades), 2)
        position_value = round(allocated_open + unrealized, 2)
        equity = round(cash + position_value, 2)
        sleeve_target = round(max(equity, starting) / max(1, len(STRATEGY_NAMES)), 2)
        total_pnl = round(equity - starting, 2)
        total_return_pct = round((total_pnl / starting) * 100.0, 2) if starting > 0 else 0.0
        open_risk = round(sum(float(t.get("risk_amount") or 0.0) for t in open_trades), 2)
        open_target_profit = round(sum(float(t.get("target_profit_amount") or 0.0) for t in open_trades), 2)

        wins = sum(1 for t in closed_trades if (t.get("realized_pnl") or 0) > 0)
        losses = sum(1 for t in closed_trades if (t.get("realized_pnl") or 0) <= 0)
        win_rate = round((wins / len(closed_trades)) * 100.0, 1) if closed_trades else None

        strategy_stats = self.get_strategy_breakdown(trades, sleeve_target=sleeve_target)
        active_strats = [s for s in strategy_stats if s["trades_count"] > 0]
        best_strategy = active_strats[0] if active_strats else strategy_stats[0]

        # Build cumulative equity curve points (earliest -> latest)
        curve: List[Dict[str, Any]] = [{"label": "Start", "equity": starting, "pnl": 0.0}]
        running_realized = 0.0
        for ct in sorted(closed_trades, key=lambda x: x["id"]):
            running_realized += float(ct.get("realized_pnl") or 0.0)
            curve.append(
                {
                    "label": ct["ticker"],
                    "equity": round(starting + running_realized, 2),
                    "pnl": round(running_realized, 2),
                }
            )
        if unrealized != 0 or not closed_trades:
            curve.append({"label": "Live", "equity": equity, "pnl": total_pnl})

        monthly_growth = self.compute_monthly_growth(trades, starting_balance=starting)
        m_info = _market_open_info()
        eff_state = self.state
        if eff_state == "READY" and not m_info["is_open"]:
            eff_state = "WAITING_MARKET_OPEN"

        return {
            "agent": {
                "name": "Test5KAgent",
                "state": eff_state,
                "autonomous": True,
                "hold_rule": "T+1",
                "rr_ratio": "3:1",
                "exit_profile": acc.get("exit_profile") or "BREAKEVEN_1_5R",
                "market_open": m_info["is_open"],
                "market_session": m_info["session"],
                "next_market_open": m_info["next_open"],
                "ny_time": m_info["ny_time"],
                "auto_enabled": bool(acc.get("auto_enabled", 1)),
                "cycle_count": self.cycle_count,
                "last_cycle_at": acc.get("last_cycle_at"),
                "next_cycle_at": self.next_cycle_at,
                "last_action_summary": self.last_action_summary,
                "last_error": self.last_error,
            },
            "account": {
                "starting_balance": starting,
                "cash_balance": cash,
                "allocated_capital": allocated_open,
                "position_value": position_value,
                "equity": equity,
                "realized_pnl": realized,
                "unrealized_pnl": unrealized,
                "total_pnl": total_pnl,
                "total_return_pct": total_return_pct,
                "open_risk_1r": open_risk,
                "open_target_3r": open_target_profit,
                "sleeve_target_usd": sleeve_target,
                "max_positions": int(acc.get("max_positions") or 18),
                "risk_pct_per_trade": float(acc.get("risk_pct_per_trade") or 1.0),
                "open_count": len(open_trades),
                "closed_count": len(closed_trades),
                "total_trades": len(trades),
                "wins": wins,
                "losses": losses,
                "win_rate_pct": win_rate,
                "unique_companies_count": len({t["company_key"] for t in trades}),
                "open_unique_companies": len({t["company_key"] for t in open_trades}),
            },
            "best_strategy": best_strategy,
            "strategy_stats": strategy_stats,
            "monthly_growth": monthly_growth,
            "equity_curve": curve,
            "trades": trades,
        }

    def start_background_loop(self, initial_delay_sec: float = 15.0) -> None:
        """Start continuous autonomous real-market 3:1 trading & monitoring daemon."""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            if self._stop_event.wait(initial_delay_sec):
                return
            # Wait cleanly until boot scans settle so Render 512MB RAM stays low
            waited = 0.0
            while waited < 180.0 and not self._stop_event.is_set() and (
                main_agent.state in ("INITIALIZING", "SCANNING", "UPDATING_OUTCOMES")
                or recommendation_agent.state in ("IDLE", "SCANNING")
            ):
                if self._stop_event.wait(3.0):
                    return
                waited += 3.0

            while not self._stop_event.is_set():
                try:
                    acc = get_test5k_account()
                    if acc.get("auto_enabled", 1):
                        self.run_demo_cycle(sync_first=True)
                    else:
                        self.sync_open_positions()
                    self.cycle_count += 1
                except Exception as exc:
                    logger.warning("Test5K autonomous loop error: %s", exc)
                    self.state = "ERROR"
                    self.last_error = str(exc)

                m_info = _market_open_info()
                if m_info["is_open"]:
                    interval_sec = 300
                elif m_info["seconds_to_open"] > 0:
                    # Sleep cleanly up to 15m, then wake 15s after the 09:30 EST opening bell
                    interval_sec = min(900, max(20, m_info["seconds_to_open"] + 15))
                else:
                    interval_sec = 900
                self.next_cycle_at = (
                    (datetime.now(NY_TZ) + timedelta(seconds=interval_sec)).strftime("%H:%M EST")
                    if m_info["is_open"]
                    else m_info["next_open"]
                )
                if self._stop_event.wait(interval_sec):
                    return

        self._thread = threading.Thread(target=_loop, name="Test5KAgentLoop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()


test5k_agent = Test5KAgent()
