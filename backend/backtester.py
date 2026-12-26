"""On-Demand 2-Year Strategy Backtester Engine for EarningsEdge 2-Yr Research Lab."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import yfinance as yf

DEFAULT_BACKTEST_UNIVERSE = [
    "NVDA", "AAPL", "MSFT", "AMZN", "META", "GOOGL", "AVGO", "AMD",
    "NFLX", "CRM", "TSLA", "PLTR", "SMCI", "ANF", "COST", "WMT",
    "LLY", "JPM", "GS", "XOM",
]


def _wilder_rsi(close: pd.Series, length: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_g = gain.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    avg_l = loss.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()
    rs = avg_g / avg_l.replace(0.0, np.nan)
    return 100.0 - (100.0 / (1.0 + rs))


def _wilder_atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    h = df["High"].astype(float)
    l = df["Low"].astype(float)
    c = df["Close"].astype(float)
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / length, adjust=False, min_periods=length).mean()


def run_custom_strategy_backtest(
    symbols: Optional[List[str]] = None,
    rsi_min: float = 40.0,
    rsi_max: float = 68.0,
    vol_surge_min: float = 1.25,
    require_above_ema200: bool = True,
    require_green_candle: bool = True,
    stop_atr_mult: float = 2.0,
    rr_target: float = 3.0,
    max_hold_bars: int = 20,
    risk_per_trade_usd: float = 100.0,
) -> Dict[str, Any]:
    """Simulate a 2-year daily strategy across a curated or custom symbol basket."""
    clean_syms = [s.strip().upper().replace(".", "-") for s in (symbols or []) if s.strip()]
    if not clean_syms:
        clean_syms = list(DEFAULT_BACKTEST_UNIVERSE)
    clean_syms = clean_syms[:20]

    raw = yf.download(
        tickers=clean_syms,
        period="2y",
        interval="1d",
        group_by="ticker",
        auto_adjust=False,
        progress=False,
        threads=True,
    )
    if raw is None or raw.empty:
        return {"error": "Unable to download 2-year market bars from Yahoo Finance.", "trades": [], "equity_curve": []}

    all_trades: List[Dict[str, Any]] = []
    multi = isinstance(raw.columns, pd.MultiIndex)

    for sym in clean_syms:
        try:
            df = raw[sym].copy() if multi else raw.copy()
        except Exception:
            continue
        df = df.dropna(subset=["Open", "High", "Low", "Close"]).copy()
        if len(df) < 220:
            continue
        if "Volume" not in df.columns:
            df["Volume"] = 0.0

        close = df["Close"].astype(float)
        open_s = df["Open"].astype(float)
        high = df["High"].astype(float)
        low = df["Low"].astype(float)
        vol = df["Volume"].astype(float).fillna(0.0)

        ema20 = close.ewm(span=20, adjust=False).mean()
        ema200 = close.ewm(span=200, adjust=False).mean()
        rsi = _wilder_rsi(close, 14)
        atr = _wilder_atr(df, 14)
        vol_2d = vol.rolling(2).mean()
        vol_prior3d = vol.shift(2).rolling(3).mean()
        vol_surge = vol_2d / vol_prior3d.replace(0.0, np.nan)

        i = 205
        n = len(df)
        while i < n - 3:
            c = float(close.iloc[i])
            o = float(open_s.iloc[i])
            r = float(rsi.iloc[i]) if pd.notna(rsi.iloc[i]) else 50.0
            a = float(atr.iloc[i]) if pd.notna(atr.iloc[i]) else c * 0.025
            vs = float(vol_surge.iloc[i]) if pd.notna(vol_surge.iloc[i]) else 1.0
            e20 = float(ema20.iloc[i])
            e200 = float(ema200.iloc[i])

            cond_rsi = rsi_min <= r <= rsi_max
            cond_vol = vs >= vol_surge_min
            cond_ema = (not require_above_ema200) or (c > e200 and c >= e20 * 0.98)
            cond_green = (not require_green_candle) or (c >= o)

            if cond_rsi and cond_vol and cond_ema and cond_green and a > 0:
                entry = c
                risk_ps = max(entry * 0.015, stop_atr_mult * a)
                sl = entry - risk_ps
                tp = entry + rr_target * risk_ps
                shares = risk_per_trade_usd / risk_ps

                exit_px = float(close.iloc[min(n - 1, i + max_hold_bars)])
                exit_date = df.index[min(n - 1, i + max_hold_bars)].strftime("%Y-%m-%d")
                outcome = "TIME_EXIT"
                bars_held = max_hold_bars

                for j in range(i + 1, min(n, i + max_hold_bars + 1)):
                    bar_low = float(low.iloc[j])
                    bar_high = float(high.iloc[j])
                    if bar_low <= sl:
                        exit_px = sl
                        exit_date = df.index[j].strftime("%Y-%m-%d")
                        outcome = "SL_HIT"
                        bars_held = j - i
                        break
                    if bar_high >= tp:
                        exit_px = tp
                        exit_date = df.index[j].strftime("%Y-%m-%d")
                        outcome = "TP_HIT"
                        bars_held = j - i
                        break

                pnl = round((exit_px - entry) * shares, 2)
                ret_pct = round(((exit_px - entry) / entry) * 100.0, 2)
                r_mult = round((exit_px - entry) / risk_ps, 2)
                all_trades.append({
                    "ticker": sym,
                    "entry_date": df.index[i].strftime("%Y-%m-%d"),
                    "exit_date": exit_date,
                    "entry_price": round(entry, 2),
                    "stop_loss": round(sl, 2),
                    "take_profit": round(tp, 2),
                    "exit_price": round(exit_px, 2),
                    "rsi": round(r, 1),
                    "vol_surge": round(vs, 2),
                    "outcome": outcome,
                    "bars_held": bars_held,
                    "r_multiple": r_mult,
                    "return_pct": ret_pct,
                    "pnl_usd": pnl,
                })
                i += bars_held + 2
                continue
            i += 1

    all_trades.sort(key=lambda t: t["exit_date"])

    starting_cap = 10000.0
    equity = starting_cap
    peak = starting_cap
    max_dd_pct = 0.0
    curve = [{"label": "Start", "equity": starting_cap}]

    gross_win = 0.0
    gross_loss = 0.0
    wins = 0
    for tr in all_trades:
        p = float(tr["pnl_usd"])
        equity = round(equity + p, 2)
        if p > 0:
            gross_win += p
            wins += 1
        else:
            gross_loss += abs(p)
        if equity > peak:
            peak = equity
        dd = ((peak - equity) / peak) * 100.0 if peak > 0 else 0.0
        if dd > max_dd_pct:
            max_dd_pct = dd
        curve.append({"label": f"{tr['ticker']} {tr['exit_date'][5:]}", "equity": equity})

    total = len(all_trades)
    losses = total - wins
    win_rate = round((wins / total) * 100.0, 1) if total else 0.0
    pf = round(gross_win / gross_loss, 2) if gross_loss > 0 else (round(gross_win, 2) if gross_win > 0 else 0.0)
    avg_ret = round(sum(t["return_pct"] for t in all_trades) / total, 2) if total else 0.0
    avg_r = round(sum(t["r_multiple"] for t in all_trades) / total, 2) if total else 0.0
    net_pnl = round(equity - starting_cap, 2)
    total_ret_pct = round((net_pnl / starting_cap) * 100.0, 2)

    return {
        "summary": {
            "symbols_tested": len(clean_syms),
            "trades_count": total,
            "wins": wins,
            "losses": losses,
            "win_rate_pct": win_rate,
            "profit_factor": pf,
            "net_pnl_usd": net_pnl,
            "total_return_pct": total_ret_pct,
            "ending_equity": equity,
            "max_drawdown_pct": round(max_dd_pct, 2),
            "avg_return_pct": avg_ret,
            "avg_r_multiple": avg_r,
        },
        "equity_curve": curve,
        "trades": list(reversed(all_trades))[:80],
    }
