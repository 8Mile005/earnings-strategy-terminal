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
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import yfinance as yf

from .agent import _market_session_label, main_agent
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
from .market_data import NY_TZ, is_us_trading_day, ny_today
from .recommendation_agent import recommendation_agent

logger = logging.getLogger(__name__)

STRATEGY_NAMES = [
    "Pre-Earnings Strategy",
    "Bullish Ideas Lab",
    "ACF 10-K Valuation",
    "Multi-Strategy Consensus",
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
) -> Optional[Dict[str, float]]:
    """Compute disciplined 3:1 share size within available demo cash without leverage."""
    if entry <= 0 or stop_loss <= 0 or stop_loss >= entry or cash_balance < 60.0:
        return None
    risk_per_share = round(entry - stop_loss, 4)
    # Guarantee exact 3:1 TP distance
    exact_tp = round(entry + 3.0 * risk_per_share, 2)
    target_tp = take_profit if abs((take_profit - entry) / risk_per_share - 3.0) < 0.05 else exact_tp

    target_risk_usd = max(25.0, equity * (risk_pct_per_trade / 100.0))
    max_cap_usd = min(cash_balance * 0.96, max(950.0, equity * 0.21))

    ideal_shares = target_risk_usd / risk_per_share
    cap_shares = max_cap_usd / entry
    shares = round(min(ideal_shares, cap_shares), 2)
    if shares <= 0:
        return None

    alloc = round(shares * entry, 2)
    if alloc > cash_balance:
        shares = round((cash_balance * 0.95) / entry, 2)
        alloc = round(shares * entry, 2)
    if shares <= 0 or alloc < 50.0:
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
        """Update live mark-to-market P&L and settle any real-market TP (+3R) or SL (-1R) hits."""
        open_trades = list_test5k_trades(status="OPEN", limit=100)
        tp_hits = 0
        sl_hits = 0
        updated = 0

        if not open_trades:
            return {"checked": 0, "updated": 0, "tp_hits": 0, "sl_hits": 0}

        def _check_one(tr: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[float], List[Dict[str, Any]]]:
            px, bars = _fetch_real_bars_since(tr["ticker"], tr["opened_at"])
            return tr, px, bars

        with ThreadPoolExecutor(max_workers=2) as ex:
            futs = [ex.submit(_check_one, tr) for tr in open_trades]
            for fut in as_completed(futs):
                tr, latest_close, bars = fut.result()
                sl = float(tr["stop_loss"])
                tp = float(tr["take_profit"])
                closed = False
                for b in bars:
                    if b["low"] <= sl:
                        close_test5k_trade(
                            tr["id"],
                            exit_price=sl,
                            status="CLOSED_SL",
                            exit_reason=f"Real Market Low (${b['low']:.2f}) triggered -1R SL at {b['time']}",
                        )
                        sl_hits += 1
                        closed = True
                        break
                    if b["high"] >= tp:
                        close_test5k_trade(
                            tr["id"],
                            exit_price=tp,
                            status="CLOSED_TP",
                            exit_reason=f"Real Market High (${b['high']:.2f}) hit +3R TP at {b['time']}",
                        )
                        tp_hits += 1
                        closed = True
                        break
                if not closed and latest_close is not None and latest_close > 0:
                    update_open_test5k_mark_to_market(tr["id"], latest_close)
                    updated += 1

        return {"checked": len(open_trades), "updated": updated, "tp_hits": tp_hits, "sl_hits": sl_hits}

    def execute_symbol_demo(
        self,
        symbol: str,
        strategy_override: Optional[str] = None,
        entry_mode: str = "market",
    ) -> Dict[str, Any]:
        """Open a single real-market 3:1 demo trade in the $5K account."""
        sym = symbol.strip().upper()
        open_trades = list_test5k_trades(status="OPEN", limit=50)
        if any(t["ticker"] == sym for t in open_trades):
            raise ValueError(f"{sym} already has an OPEN position in Test 5K.")

        rec = recommendation_agent.analyze_symbol(sym, entry_mode=entry_mode)
        if rec.get("error"):
            raise ValueError(rec["error"])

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
            risk_pct_per_trade=float(acc.get("risk_pct_per_trade") or 2.0),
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
            }
        )
        return trade_row

    def _gather_candidates(self) -> List[Tuple[str, Optional[str], Dict[str, Any]]]:
        """Collect diverse candidate trades labeled across all website strategies."""
        candidates: List[Tuple[str, Optional[str], Dict[str, Any]]] = []
        seen: set[str] = set()

        # 1. Live Pre-Earnings PASS tickers from MainMarketAgent
        try:
            settings = get_settings()
            evaluated = main_agent.get_evaluated_stocks(settings)
            for row in evaluated:
                if row.get("strategy_status") == "PASS" and (row.get("days_before_earnings") or 99) <= 2:
                    sym = (row.get("ticker") or "").upper()
                    if sym and sym not in seen:
                        rec = recommendation_agent.analyze_symbol(sym, entry_mode="market")
                        if not rec.get("error"):
                            candidates.append(("Pre-Earnings Strategy", None, rec))
                            seen.add(sym)
                if len(candidates) >= 2:
                    break
        except Exception as exc:
            logger.debug("Test5K Pre-Earnings candidate gather note: %s", exc)

        # 2. Multi-Strategy, Bullish Ideas Lab, and ACF 10-K picks from RecommendationAgent cache (fast fallback if cold)
        basket_recs = (recommendation_agent._cached_scan or {}).get("recommendations")
        if not basket_recs:
            quick_pool = ["ABG", "GPI", "LAD", "AAPL", "META", "NVDA"]
            basket_recs = []
            for sym in quick_pool:
                if sym in seen:
                    continue
                rec = recommendation_agent.analyze_symbol(sym, entry_mode="market")
                if not rec.get("error"):
                    basket_recs.append(rec)
            recommendation_agent.start_background_scan(force_refresh=False)

        for rec in basket_recs:
            sym = rec["symbol"]
            if sym in seen:
                continue
            if rec.get("action") in ("STRONG BUY", "BUY") or (rec.get("composite_score") or 0) >= 54.0:
                strat_name, _ = _classify_primary_strategy(rec)
                candidates.append((strat_name, None, rec))
                seen.add(sym)

        # Prioritize strategy diversity so multiple strategies get real-market benchmarks
        by_strat: Dict[str, List[Tuple[str, Optional[str], Dict[str, Any]]]] = {}
        for item in candidates:
            by_strat.setdefault(item[0], []).append(item)
        ordered: List[Tuple[str, Optional[str], Dict[str, Any]]] = []
        round_idx = 0
        while len(ordered) < len(candidates):
            added = False
            for sname in STRATEGY_NAMES:
                lst = by_strat.get(sname, [])
                if round_idx < len(lst):
                    ordered.append(lst[round_idx])
                    added = True
            if not added:
                break
            round_idx += 1
        return ordered

    def run_demo_cycle(self, sync_first: bool = True) -> Dict[str, Any]:
        """Execute one autonomous Test 5K real-market cycle (sync + deploy available cash)."""
        with self._lock:
            self._is_running = True
            self.state = "TRADING"
            self.last_error = None
        try:
            sync_res = self.sync_open_positions() if sync_first else {"checked": 0, "updated": 0, "tp_hits": 0, "sl_hits": 0}
            acc = get_test5k_account()
            open_trades = list_test5k_trades(status="OPEN", limit=100)
            max_pos = int(acc.get("max_positions") or 5)
            cash = float(acc.get("cash_balance") or 0.0)
            opened_new: List[Dict[str, Any]] = []

            if len(open_trades) < max_pos and cash >= 150.0:
                open_syms = {t["ticker"] for t in open_trades}
                candidates = self._gather_candidates()
                unrealized = sum(float(t.get("unrealized_pnl") or 0.0) for t in open_trades)
                allocated = sum(float(t.get("allocated_capital") or 0.0) for t in open_trades)
                equity = cash + allocated + unrealized

                for strat_name, _detail, rec in candidates:
                    if len(open_trades) + len(opened_new) >= max_pos or cash < 150.0:
                        break
                    sym = rec["symbol"]
                    if sym in open_syms:
                        continue
                    plan = rec.get("market_plan") or rec.get("trade_plan")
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
                        risk_pct_per_trade=float(acc.get("risk_pct_per_trade") or 2.0),
                    )
                    if not sized:
                        continue
                    strat_label, strat_detail = _classify_primary_strategy(rec)
                    if strat_name == "Pre-Earnings Strategy":
                        strat_label = "Pre-Earnings Strategy"
                    try:
                        created = insert_test5k_trade(
                            {
                                "ticker": sym,
                                "company_name": rec.get("name") or sym,
                                "strategy_name": strat_label,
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
                            }
                        )
                        opened_new.append(created)
                        open_syms.add(sym)
                        cash = round(cash - sized["allocated_capital"], 2)
                    except Exception as exc:
                        logger.debug("Skipping %s insert in Test5K: %s", sym, exc)

            now_str = datetime.now(NY_TZ).strftime("%Y-%m-%d %H:%M:%S EST")
            update_test5k_account(last_cycle_at=now_str)
            self.last_action_summary = (
                f"Synced {sync_res['checked']} open · +{sync_res['tp_hits']} TP / -{sync_res['sl_hits']} SL · Opened {len(opened_new)} trades"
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

    def get_strategy_breakdown(self, trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Aggregate realized & unrealized performance grouped strictly by strategy_name."""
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

    def get_dashboard_payload(self) -> Dict[str, Any]:
        """Build complete account KPIs, strategy analytics, equity curve, and trade ledger."""
        acc = get_test5k_account()
        trades = list_test5k_trades(limit=500)
        today_d = ny_today()
        for t in trades:
            opened_d, earliest_d, can_sell = _t1_eligibility(t["opened_at"], current_ny_date=today_d)
            t["opened_ny_date"] = opened_d.strftime("%Y-%m-%d")
            t["earliest_exit_date"] = earliest_d.strftime("%Y-%m-%d")
            t["can_sell_now"] = can_sell
        open_trades = [t for t in trades if t["status"] == "OPEN"]
        closed_trades = [t for t in trades if t["status"] != "OPEN"]

        starting = float(acc.get("starting_balance") or 5000.0)
        cash = float(acc.get("cash_balance") or 0.0)
        allocated_open = round(sum(float(t.get("allocated_capital") or 0.0) for t in open_trades), 2)
        unrealized = round(sum(float(t.get("unrealized_pnl") or 0.0) for t in open_trades), 2)
        realized = round(sum(float(t.get("realized_pnl") or 0.0) for t in closed_trades), 2)
        position_value = round(allocated_open + unrealized, 2)
        equity = round(cash + position_value, 2)
        total_pnl = round(equity - starting, 2)
        total_return_pct = round((total_pnl / starting) * 100.0, 2) if starting > 0 else 0.0
        open_risk = round(sum(float(t.get("risk_amount") or 0.0) for t in open_trades), 2)
        open_target_profit = round(sum(float(t.get("target_profit_amount") or 0.0) for t in open_trades), 2)

        wins = sum(1 for t in closed_trades if (t.get("realized_pnl") or 0) > 0)
        losses = sum(1 for t in closed_trades if (t.get("realized_pnl") or 0) <= 0)
        win_rate = round((wins / len(closed_trades)) * 100.0, 1) if closed_trades else None

        strategy_stats = self.get_strategy_breakdown(trades)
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

        return {
            "agent": {
                "name": "Test5KAgent",
                "state": self.state,
                "autonomous": True,
                "hold_rule": "T+1",
                "rr_ratio": "3:1",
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
                "max_positions": int(acc.get("max_positions") or 5),
                "risk_pct_per_trade": float(acc.get("risk_pct_per_trade") or 2.0),
                "open_count": len(open_trades),
                "closed_count": len(closed_trades),
                "total_trades": len(trades),
                "wins": wins,
                "losses": losses,
                "win_rate_pct": win_rate,
            },
            "best_strategy": best_strategy,
            "strategy_stats": strategy_stats,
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

                session = _market_session_label()
                interval_sec = 300 if session in ("PRE-MARKET", "MARKET OPEN", "AFTER-HOURS") else 1800
                self.next_cycle_at = (datetime.now(NY_TZ) + timedelta(seconds=interval_sec)).strftime("%H:%M EST")
                if self._stop_event.wait(interval_sec):
                    return

        self._thread = threading.Thread(target=_loop, name="Test5KAgentLoop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()


test5k_agent = Test5KAgent()
