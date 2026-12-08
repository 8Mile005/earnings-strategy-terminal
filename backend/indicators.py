"""Technical indicators and strategy metric calculations matching TradingView / Finviz conventions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


def compute_rsi_wilder(close: pd.Series, period: int = 14) -> Optional[float]:
    if len(close) < period + 2:
        return None
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    last_gain = float(avg_gain.iloc[-1])
    last_loss = float(avg_loss.iloc[-1])
    if last_loss == 0:
        return 100.0
    rs = last_gain / last_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def compute_adx_dmi_wilder(df: pd.DataFrame, period: int = 14) -> Dict[str, Optional[float]]:
    if len(df) < period * 2 + 2:
        return {"adx": None, "di_plus": None, "di_minus": None, "dmi": None}

    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    close = df["Close"].astype(float)

    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    plus_dm_s = pd.Series(plus_dm, index=df.index)
    minus_dm_s = pd.Series(minus_dm, index=df.index)

    atr = tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    plus_di = 100.0 * (plus_dm_s.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean() / atr.replace(0, np.nan))
    minus_di = 100.0 * (minus_dm_s.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean() / atr.replace(0, np.nan))

    dx = 100.0 * ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan))
    adx = dx.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    di_p = float(plus_di.iloc[-1]) if pd.notna(plus_di.iloc[-1]) else None
    di_m = float(minus_di.iloc[-1]) if pd.notna(minus_di.iloc[-1]) else None
    adx_val = float(adx.iloc[-1]) if pd.notna(adx.iloc[-1]) else None
    dmi_net = round(di_p - di_m, 1) if (di_p is not None and di_m is not None) else None

    return {
        "adx": round(adx_val, 2) if adx_val is not None else None,
        "di_plus": round(di_p, 2) if di_p is not None else None,
        "di_minus": round(di_m, 2) if di_m is not None else None,
        "dmi": dmi_net,
    }


def compute_ema_series(close: pd.Series, period: int = 200) -> pd.Series:
    return close.ewm(span=period, adjust=False).mean()


def compute_perf_pct(close: pd.Series, trading_days: int) -> Optional[float]:
    if len(close) <= trading_days:
        return None
    past = float(close.iloc[-(trading_days + 1)])
    curr = float(close.iloc[-1])
    if past == 0:
        return None
    return round(((curr / past) - 1.0) * 100.0, 2)


def compute_ytd_perf(df: pd.DataFrame) -> Optional[float]:
    if df.empty:
        return None
    curr_year = df.index[-1].year
    prev_year_rows = df[df.index.year < curr_year]
    if not prev_year_rows.empty:
        base = float(prev_year_rows["Close"].iloc[-1])
    else:
        base = float(df["Close"].iloc[0])
    curr = float(df["Close"].iloc[-1])
    if base == 0:
        return None
    return round(((curr / base) - 1.0) * 100.0, 2)


def compute_weekly_volatility(df: pd.DataFrame) -> Optional[float]:
    """Finviz-style 5-day average daily high-low range as % of close."""
    if len(df) < 5:
        return None
    recent = df.tail(5)
    daily_range_pct = ((recent["High"] - recent["Low"]) / recent["Close"].replace(0, np.nan)) * 100.0
    val = daily_range_pct.mean()
    return round(float(val), 2) if pd.notna(val) else None


def compute_relative_volume(df: pd.DataFrame, window: int = 20) -> Optional[float]:
    if len(df) < window + 1:
        return None
    latest_vol = float(df["Volume"].iloc[-1])
    avg_vol = float(df["Volume"].iloc[-(window + 1):-1].mean())
    if avg_vol <= 0:
        return None
    return round(latest_vol / avg_vol, 2)


def compute_pre_earnings_volume_surge(df: pd.DataFrame) -> Dict[str, Any]:
    """Compare recent 2-day volume candles against prior 3-day candles & detect green-day buying surges."""
    if df is None or len(df) < 6:
        return {"vol_2d_vs_prior3d": None, "max_pre2d_vs_prior3d": None, "up_vol_surge": False}
    vol = df["Volume"].astype(float)
    close = df["Close"].astype(float)
    v1 = float(vol.iloc[-1])
    v2 = float(vol.iloc[-2])
    prior3 = float(vol.iloc[-5:-2].mean())
    if prior3 <= 0:
        return {"vol_2d_vs_prior3d": None, "max_pre2d_vs_prior3d": None, "up_vol_surge": False}
    vol_2d_ratio = round(((v1 + v2) / 2.0) / prior3, 2)
    max_2d_ratio = round(max(v1, v2) / prior3, 2)
    up1 = float(close.iloc[-1]) > float(close.iloc[-2]) and v1 >= prior3 * 1.25
    up2 = float(close.iloc[-2]) > float(close.iloc[-3]) and v2 >= prior3 * 1.25
    return {
        "vol_2d_vs_prior3d": vol_2d_ratio,
        "max_pre2d_vs_prior3d": max_2d_ratio,
        "up_vol_surge": bool(up1 or up2),
    }


def compute_historical_earnings_volatility(
    df: pd.DataFrame,
    past_earnings_dates: List[str],
) -> Dict[str, Any]:
    """Compute average absolute 1-day earnings move % from historical report dates."""
    if df.empty or not past_earnings_dates:
        return {"earnings_volatility": None, "samples": 0, "moves": []}

    idx_dates = pd.to_datetime(df.index).tz_localize(None).normalize()
    close = df["Close"].astype(float).values
    moves: List[Dict[str, Any]] = []

    for ed_str in past_earnings_dates[:8]:
        try:
            ed = pd.Timestamp(ed_str).normalize()
        except Exception:
            continue
        # Find nearest trading day >= ed
        pos_arr = np.where(idx_dates >= ed)[0]
        if len(pos_arr) == 0:
            continue
        pos = int(pos_arr[0])
        if pos == 0:
            continue
        # Check same day vs next day reaction; take max abs 1-day move around ed (pos-1->pos or pos->pos+1)
        m1 = ((close[pos] / close[pos - 1]) - 1.0) * 100.0 if close[pos - 1] else 0.0
        m2 = ((close[pos + 1] / close[pos]) - 1.0) * 100.0 if (pos + 1 < len(close) and close[pos]) else 0.0
        chosen = m1 if abs(m1) >= abs(m2) else m2
        moves.append({"date": ed_str, "move_pct": round(float(chosen), 2)})

    if not moves:
        return {"earnings_volatility": None, "samples": 0, "moves": []}

    avg_abs = sum(abs(m["move_pct"]) for m in moves) / len(moves)
    return {
        "earnings_volatility": round(avg_abs, 2),
        "samples": len(moves),
        "moves": moves,
    }


def compute_all_indicators(
    df: pd.DataFrame,
    past_earnings_dates: Optional[List[str]] = None,
    rel_vol_threshold: float = 1.0,
) -> Dict[str, Any]:
    """Compute full set of technical and strategy metrics from OHLCV history."""
    if df is None or df.empty:
        return {}

    df = df.sort_index()
    close = df["Close"].astype(float)
    price = round(float(close.iloc[-1]), 2)

    ema_200_series = compute_ema_series(close, 200)
    ema_200 = round(float(ema_200_series.iloc[-1]), 2) if len(close) >= 50 else None
    above_ema_200 = (price > ema_200) if ema_200 is not None else None

    rsi = compute_rsi_wilder(close, 14)
    adx_dmi = compute_adx_dmi_wilder(df, 14)
    rel_vol = compute_relative_volume(df, 20)
    vol_2_3 = compute_pre_earnings_volume_surge(df)
    rel_vol_label = (
        ("GOOD" if rel_vol >= rel_vol_threshold else "BAD")
        if rel_vol is not None
        else "N/A"
    )
    vol_weekly = compute_weekly_volatility(df)

    perf_1w = compute_perf_pct(close, 5)
    perf_1m = compute_perf_pct(close, 21)
    perf_3m = compute_perf_pct(close, 63)  # Perf Quarter
    perf_6m = compute_perf_pct(close, 126)
    perf_1y = compute_perf_pct(close, 252)
    perf_ytd = compute_ytd_perf(df)

    perf_list = [perf_1w, perf_1m, perf_3m, perf_6m, perf_1y, perf_ytd]
    valid_perfs = [p for p in perf_list if p is not None]
    perf_others_score = sum(1 for p in valid_perfs if p > 0) if valid_perfs else None

    ev_info = compute_historical_earnings_volatility(df, past_earnings_dates or [])
    earnings_vol = ev_info["earnings_volatility"]
    if earnings_vol is None and vol_weekly is not None:
        # Fallback estimate if past earnings dates are unavailable
        earnings_vol = round(vol_weekly * 2.2, 2)

    # Chart points (last 180 trading days)
    chart_df = df.tail(180).copy()
    chart_ema = ema_200_series.tail(180)
    candles = []
    ema_line = []
    for dt, row in chart_df.iterrows():
        t_str = dt.strftime("%Y-%m-%d")
        candles.append(
            {
                "time": t_str,
                "open": round(float(row["Open"]), 2),
                "high": round(float(row["High"]), 2),
                "low": round(float(row["Low"]), 2),
                "close": round(float(row["Close"]), 2),
                "volume": int(row["Volume"]) if pd.notna(row["Volume"]) else 0,
            }
        )
        ema_val = chart_ema.loc[dt]
        if pd.notna(ema_val):
            ema_line.append({"time": t_str, "value": round(float(ema_val), 2)})

    return {
        "price": price,
        "perf_quarter": perf_3m,
        "perf_breakdown": {
            "1W": perf_1w,
            "1M": perf_1m,
            "3M": perf_3m,
            "6M": perf_6m,
            "1Y": perf_1y,
            "YTD": perf_ytd,
        },
        "perf_others_score": perf_others_score,
        "perf_others_total": len(valid_perfs) if valid_perfs else 6,
        "earnings_volatility": earnings_vol,
        "earnings_moves_history": ev_info["moves"],
        "dmi": adx_dmi["dmi"],
        "di_plus": adx_dmi["di_plus"],
        "di_minus": adx_dmi["di_minus"],
        "adx": adx_dmi["adx"],
        "rsi": rsi,
        "rel_vol_ratio": rel_vol,
        "rel_vol_label": rel_vol_label,
        "vol_2d_vs_prior3d": vol_2_3["vol_2d_vs_prior3d"],
        "max_pre2d_vs_prior3d": vol_2_3["max_pre2d_vs_prior3d"],
        "up_vol_surge": vol_2_3["up_vol_surge"],
        "volatility_weekly": vol_weekly,
        "ema_200": ema_200,
        "above_ema_200": above_ema_200,
        "candles": candles,
        "ema_200_series": ema_line,
    }
