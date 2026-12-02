"""Bullish pattern & strategy scanner with 2-year Top-1000 US stock empirical benchmarks."""

from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

BENCHMARK_PATH = Path(__file__).resolve().parent / "bullish_benchmark_2y.json"
_BENCHMARK_CACHE: Optional[Dict[str, Any]] = None
_OHLCV_LOCK = threading.Lock()
_OHLCV_CACHE: Dict[str, Tuple[float, pd.DataFrame]] = {}
_MAX_OHLCV_CACHE = 24

PATTERN_DESCRIPTIONS: Dict[str, str] = {
    "Ind: MACD Bullish Divergence": "Price makes a lower low while MACD prints a higher low, confirming fading selling pressure and momentum shift.",
    "Setup: Wyckoff Spring": "Price briefly undercuts 30-day support to shake out stops, then snaps back above support on >1.2x volume.",
    "Candle: Bullish Belt Hold": "Opens near session low after a pullback and rallies strongly to close near the high.",
    "Chart: Island Reversal (Bottom)": "Downside gap followed by a cluster and an upside gap leaving an isolated bottom island.",
    "Candle: Bullish Kicker": "Red candle immediately followed by an upside gap-open and strong green continuation bar.",
    "Candle: Bullish Marubozu": "Full-bodied green bar (>=85% body, >=1.2x ATR) showing buyers dominated open to close.",
    "Ind: RSI Bullish Divergence": "Price prints a lower low while RSI(14) makes a higher low below 50, signaling upside reversal.",
    "Ind: RSI(14) Oversold Bounce (>30)": "RSI(14) crosses back above 30 from oversold territory.",
    "Candle: Bullish Engulfing": "Green candle completely engulfs prior red body following a short-term downtrend.",
    "Chart: Inverse Head & Shoulders": "Left shoulder, deeper head, higher right shoulder, triggered on neckline breakout.",
    "Chart: Ascending Triangle": "Horizontal resistance ceiling with rising swing lows breaking upward.",
    "Setup: Breakaway Gap (>3% Vol)": "Upside gap >3% above prior high on >2x 20-day average volume.",
    "Candle: Bullish Harami Cross": "Red trend candle followed by a tight inside Doji, signaling selling exhaustion (strong 5-day edge).",
    "Setup: Break of Structure (BOS)": "Price breaks above the prior 15-day swing high after trading below 50 SMA.",
    "Ind: SuperTrend Bullish Flip": "ATR-based SuperTrend flips from bearish resistance to bullish trailing support.",
    "Chart: Flat Base / Darvas Box": "Tight <=12% 25-day horizontal range breaking out on >1.3x volume.",
    "Chart: High-Tight Flag": "Explosive >=65% surge followed by <20% shallow pullback and breakout (highest 20d avg payoff).",
    "Chart: Rounding Bottom": "Gradual U-shaped accumulation base breaking above its 60-day rim.",
    "Chart: Cup & Handle": "Rounded U-base followed by a shallow handle pullback and rim breakout.",
    "Setup: Breakout & Retest": "Breaks above 30-day resistance, pulls back to test that level as support, and bounces.",
    "Setup: VCP (Minervini)": "Progressive volatility contractions in an uptrend followed by a tight pivot breakout on volume.",
    "Strat: 20-Day High Breakout + Vol": "Closes at a new 20-day high on >1.3x 20-day average volume.",
    "Strat: Connors RSI(2) Dip": "Pullback below 5 SMA with RSI(2) < 10 inside a primary uptrend above 200 SMA.",
    "Strat: Bollinger Lower Bounce": "Touches lower Bollinger Band (20,2) above 200 SMA and closes back inside green.",
    "Strat: 52-Week High Breakout": "Breaks out to a fresh 52-week closing high.",
    "Strat: Pullback to 20 EMA (Uptrend)": "Tests rising 20 EMA in a 50>200 SMA uptrend and bounces green.",
    "Strat: Pullback to 50 SMA (Uptrend)": "Tests 50 SMA above 200 SMA and closes green above support.",
}


def load_benchmark_data() -> Dict[str, Any]:
    global _BENCHMARK_CACHE
    if _BENCHMARK_CACHE is None:
        if BENCHMARK_PATH.exists():
            with open(BENCHMARK_PATH, "r", encoding="utf-8") as f:
                _BENCHMARK_CACHE = json.load(f)
        else:
            _BENCHMARK_CACHE = {"summary": {}, "patterns": []}
    return _BENCHMARK_CACHE


def _benchmark_lookup() -> Dict[str, Dict[str, Any]]:
    data = load_benchmark_data()
    return {p["name"]: p for p in data.get("patterns", [])}


def _sma(arr: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(arr, np.nan, dtype=np.float64)
    if len(arr) < n:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[n - 1 :] = (cs[n:] - cs[:-n]) / n
    return out


def _ema(arr: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(arr, np.nan, dtype=np.float64)
    if len(arr) < n:
        return out
    alpha = 2.0 / (n + 1.0)
    out[n - 1] = np.mean(arr[:n])
    for i in range(n, len(arr)):
        out[i] = alpha * arr[i] + (1.0 - alpha) * out[i - 1]
    return out


def _rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    out = np.full_like(close, np.nan, dtype=np.float64)
    if len(close) <= n:
        return out
    delta = np.diff(close)
    gain = np.where(delta > 0, delta, 0.0)
    loss = np.where(delta < 0, -delta, 0.0)
    avg_g = float(np.mean(gain[:n]))
    avg_l = float(np.mean(loss[:n]))
    out[n] = 100.0 if avg_l == 0 else 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(n, len(delta)):
        avg_g = (avg_g * (n - 1) + gain[i]) / n
        avg_l = (avg_l * (n - 1) + loss[i]) / n
        if avg_l == 0:
            out[i + 1] = 100.0 if avg_g > 0 else 50.0
        else:
            out[i + 1] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


def _rolling_max(arr: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(arr).rolling(n, min_periods=n).max().to_numpy()


def _rolling_min(arr: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(arr).rolling(n, min_periods=n).min().to_numpy()


def _rolling_std(arr: np.ndarray, n: int) -> np.ndarray:
    return pd.Series(arr).rolling(n, min_periods=n).std(ddof=0).to_numpy()


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    prev_c = np.roll(close, 1)
    prev_c[0] = close[0]
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev_c), np.abs(low - prev_c)))
    return _sma(tr, n)


def _supertrend_bullish(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 10, mult: float = 3.0) -> np.ndarray:
    a = _atr(high, low, close, period)
    hl2 = (high + low) / 2.0
    upper = hl2 + mult * a
    lower = hl2 - mult * a
    n = len(close)
    bull = np.zeros(n, dtype=bool)
    if n <= period:
        return bull
    f_u = np.copy(upper)
    f_l = np.copy(lower)
    in_up = True
    for i in range(period, n):
        if i == period:
            in_up = close[i] > f_u[i]
            bull[i] = in_up
            continue
        f_u[i] = upper[i] if (upper[i] < f_u[i - 1] or close[i - 1] > f_u[i - 1]) else f_u[i - 1]
        f_l[i] = lower[i] if (lower[i] > f_l[i - 1] or close[i - 1] < f_l[i - 1]) else f_l[i - 1]
        if in_up and close[i] < f_l[i]:
            in_up = False
        elif not in_up and close[i] > f_u[i]:
            in_up = True
        bull[i] = in_up
    return bull


def _parabolic_sar_bullish(high: np.ndarray, low: np.ndarray, af_start: float = 0.02, af_step: float = 0.02, af_max: float = 0.20) -> np.ndarray:
    n = len(high)
    bull = np.zeros(n, dtype=bool)
    if n < 5:
        return bull
    is_up = True
    sar = low[0]
    ep = high[0]
    af = af_start
    for i in range(1, n):
        sar = sar + af * (ep - sar)
        if is_up:
            sar = min(sar, low[i - 1], low[i - 2]) if i >= 2 else min(sar, low[i - 1])
            if low[i] < sar:
                is_up = False
                sar = ep
                ep = low[i]
                af = af_start
            elif high[i] > ep:
                ep = high[i]
                af = min(af + af_step, af_max)
        else:
            sar = max(sar, high[i - 1], high[i - 2]) if i >= 2 else max(sar, high[i - 1])
            if high[i] > sar:
                is_up = True
                sar = ep
                ep = high[i]
                af = af_start
            elif low[i] < ep:
                ep = low[i]
                af = min(af + af_step, af_max)
        bull[i] = is_up
    return bull


def _obv_series(close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    n = len(close)
    out = np.zeros(n, dtype=np.float64)
    for i in range(1, n):
        if close[i] > close[i - 1]:
            out[i] = out[i - 1] + volume[i]
        elif close[i] < close[i - 1]:
            out[i] = out[i - 1] - volume[i]
        else:
            out[i] = out[i - 1]
    return out


def _apply_cooldown(sig: np.ndarray, cooldown: int) -> np.ndarray:
    if cooldown <= 0:
        return sig
    idx = np.flatnonzero(sig)
    if len(idx) == 0:
        return sig
    out = np.zeros_like(sig, dtype=bool)
    last = -cooldown - 1
    for i in idx:
        if i - last > cooldown:
            out[i] = True
            last = i
    return out


def detect_all_patterns(df: pd.DataFrame) -> Tuple[Dict[str, np.ndarray], Dict[str, Any]]:
    """Detect all 66 daily bullish technical patterns & strategies and return context series."""
    O = df["Open"].astype(float).to_numpy()
    H = df["High"].astype(float).to_numpy()
    L = df["Low"].astype(float).to_numpy()
    C = df["Close"].astype(float).to_numpy()
    V = df["Volume"].astype(float).to_numpy()
    n = len(C)

    rng = np.maximum(H - L, 1e-9)
    body = np.abs(C - O)
    is_green = C > O
    is_red = C < O
    upper_wick = H - np.maximum(O, C)
    lower_wick = np.minimum(O, C) - L

    def sh(a: np.ndarray, k: int = 1) -> np.ndarray:
        out = np.full_like(a, np.nan, dtype=np.float64)
        if k < len(a):
            out[k:] = a[:-k]
        return out

    def shb(a: np.ndarray, k: int = 1) -> np.ndarray:
        out = np.zeros_like(a, dtype=bool)
        if k < len(a):
            out[k:] = a[:-k]
        return out

    O1, H1, L1, C1 = sh(O, 1), sh(H, 1), sh(L, 1), sh(C, 1)
    O2, H2, L2, C2 = sh(O, 2), sh(H, 2), sh(L, 2), sh(C, 2)
    O3, H3, C3 = sh(O, 3), sh(H, 3), sh(C, 3)
    O4, H4, C4 = sh(O, 4), sh(H, 4), sh(C, 4)
    body1, body2, body3, body4 = sh(body, 1), sh(body, 2), sh(body, 3), sh(body, 4)
    rng1, rng2 = sh(rng, 1), sh(rng, 2)
    green1, red1 = shb(is_green, 1), shb(is_red, 1)
    green2, red2 = shb(is_green, 2), shb(is_red, 2)
    red3, green4 = shb(is_red, 3), shb(is_green, 4)

    sma5 = _sma(C, 5)
    sma10 = _sma(C, 10)
    sma20 = _sma(C, 20)
    sma50 = _sma(C, 50)
    sma150 = _sma(C, 150)
    sma200 = _sma(C, 200)
    ema10 = _ema(C, 10)
    ema12 = _ema(C, 12)
    ema20 = _ema(C, 20)
    ema26 = _ema(C, 26)
    ema200 = _ema(C, 200)

    vol20 = _sma(V, 20)
    atr14 = _atr(H, L, C, 14)
    rsi14 = _rsi(C, 14)
    rsi2 = _rsi(C, 2)

    macd_line = ema12 - ema26
    macd_sig = np.full_like(C, np.nan)
    v_m = np.flatnonzero(~np.isnan(macd_line))
    if len(v_m) >= 9:
        macd_sig[v_m[0] :] = _ema(macd_line[v_m[0] :], 9)
    macd_hist = macd_line - macd_sig

    bb_std = _rolling_std(C, 20)
    bb_up = sma20 + 2.0 * bb_std
    bb_dn = sma20 - 2.0 * bb_std
    bb_width = np.where(sma20 > 0, (bb_up - bb_dn) / sma20, np.nan)
    bb_width_min120 = _rolling_min(bb_width, min(120, max(20, n - 5)))

    in_downtrend = (C < sma10) & (C < sh(C, 5))
    in_downtrend1 = shb(in_downtrend, 1)
    in_uptrend = (C > sma50) & (sma50 > sma200)

    high20 = _rolling_max(H, 20)
    high252 = _rolling_max(H, min(252, max(60, n - 2)))

    signals: Dict[str, np.ndarray] = {}

    # 1. Candlesticks
    signals["Candle: Hammer"] = (
        in_downtrend & (body > 0.05 * rng) & (lower_wick >= 2.0 * body)
        & (upper_wick <= 0.15 * rng) & (np.minimum(O, C) >= L + 0.60 * rng)
    )
    signals["Candle: Inverted Hammer"] = (
        in_downtrend & (body > 0.05 * rng) & (upper_wick >= 2.0 * body)
        & (lower_wick <= 0.15 * rng) & (np.maximum(O, C) <= L + 0.40 * rng)
    )
    signals["Candle: Dragonfly Doji"] = (
        in_downtrend & (body <= 0.10 * rng) & (lower_wick >= 0.65 * rng) & (upper_wick <= 0.10 * rng)
    )
    signals["Candle: Bullish Marubozu"] = is_green & (body >= 0.85 * rng) & (body >= 1.2 * atr14)
    signals["Candle: Bullish Belt Hold"] = (
        in_downtrend & is_green & (lower_wick <= 0.05 * rng) & (body >= 0.70 * rng) & (O < L1)
    )
    signals["Candle: Bullish Engulfing"] = (
        in_downtrend1 & red1 & is_green & (O <= C1) & (C >= O1) & (body > body1) & (body1 > 0.1 * rng1)
    )
    signals["Candle: Piercing Line"] = (
        in_downtrend1 & red1 & is_green & (body1 >= 0.5 * rng1)
        & (O < L1) & (C > (O1 + C1) / 2.0) & (C < O1)
    )
    signals["Candle: Bullish Harami"] = (
        in_downtrend1 & red1 & is_green & (body1 >= 0.5 * rng1) & (O >= C1) & (C <= O1) & (body <= 0.5 * body1)
    )
    signals["Candle: Bullish Harami Cross"] = (
        in_downtrend1 & red1 & (body1 >= 0.5 * rng1) & (H <= O1) & (L >= C1) & (body <= 0.10 * rng)
    )
    signals["Candle: Tweezer Bottom"] = (
        in_downtrend1 & red1 & is_green & (np.abs(L - L1) <= 0.15 * atr14) & (body1 >= 0.3 * rng1)
    )
    signals["Candle: Bullish Kicker"] = (
        red1 & is_green & (O >= O1) & (body1 >= 0.4 * rng1) & (body >= 0.5 * rng)
    )
    signals["Candle: Homing Pigeon"] = (
        in_downtrend1 & red1 & is_red & (O <= O1) & (C >= C1) & (body <= 0.6 * body1)
    )
    signals["Candle: Morning Star"] = (
        shb(in_downtrend, 2) & red2 & (body2 >= 0.4 * rng2) & (body1 <= 0.35 * body2)
        & (np.maximum(O1, C1) <= C2 + 0.1 * atr14) & is_green & (C >= (O2 + C2) / 2.0)
    )
    signals["Candle: Morning Doji Star"] = (
        shb(in_downtrend, 2) & red2 & (body2 >= 0.4 * rng2) & (body1 <= 0.10 * rng1)
        & (np.maximum(O1, C1) <= C2 + 0.1 * atr14) & is_green & (C >= (O2 + C2) / 2.0)
    )
    signals["Candle: Three White Soldiers"] = (
        green2 & green1 & is_green & (body2 >= 0.5 * rng2) & (body1 >= 0.5 * rng1) & (body >= 0.5 * rng)
        & (C > C1) & (C1 > C2) & (O > O1) & (O < C1) & (O1 > O2) & (O1 < C2)
    )
    signals["Candle: Three Inside Up"] = (
        shb(in_downtrend, 2) & red2 & green1 & is_green
        & (O1 >= C2) & (C1 <= O2) & (body1 <= 0.6 * body2) & (C > O2)
    )
    signals["Candle: Three Outside Up"] = (
        shb(in_downtrend, 2) & red2 & green1 & is_green & (O1 <= C2) & (C1 >= O2) & (C > C1)
    )
    signals["Candle: Rising Three Methods"] = (
        green4 & (body4 >= 0.5 * sh(rng, 4)) & red3 & red2 & red1
        & (C3 >= O4) & (C2 >= O4) & (C1 >= O4)
        & (H3 <= H4) & (H2 <= H4) & (H1 <= H4) & is_green & (C > C4)
    )
    signals["Candle: Bullish Abandoned Baby"] = (
        shb(in_downtrend, 2) & red2 & (body1 <= 0.12 * rng1)
        & (H1 < L2) & (L > H1) & is_green & (C > (O2 + C2) / 2.0)
    )
    signals["Candle: Upside Tasuki Gap"] = (
        green2 & green1 & is_red & (L1 > H2) & (O >= O1) & (O <= C1) & (C < O1) & (C > H2)
    )
    for k in list(signals.keys()):
        signals[k] = _apply_cooldown(np.nan_to_num(signals[k], nan=False).astype(bool), 3)

    # 2. Indicator Signals
    def cross_above(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        return (a > b) & (sh(a, 1) <= sh(b, 1))

    signals["Ind: Golden Cross (50/200 SMA)"] = cross_above(sma50, sma200)
    ema_stack = (C > ema10) & (ema10 > ema20) & (ema20 > sma50) & (sma50 > sma200)
    signals["Ind: Bullish EMA/SMA Stack Start"] = ema_stack & (~shb(ema_stack, 1))
    signals["Ind: MACD Bullish Crossover"] = cross_above(macd_line, macd_sig)
    signals["Ind: MACD Zero-Line Cross"] = (macd_line > 0) & (sh(macd_line, 1) <= 0)
    signals["Ind: RSI(14) Oversold Bounce (>30)"] = (rsi14 > 30.0) & (sh(rsi14, 1) <= 30.0)
    signals["Ind: RSI(14) Centerline Cross (>50)"] = (rsi14 > 50.0) & (sh(rsi14, 1) <= 50.0)
    signals["Ind: RSI(2) Extreme Oversold (<10)"] = (rsi2 < 10.0) & (C > sma200)

    squeeze = sh(bb_width, 1) <= sh(bb_width_min120, 1) * 1.10
    signals["Ind: Bollinger Squeeze Breakout"] = squeeze & (C > bb_up) & (V > 1.2 * vol20)

    st_bull = _supertrend_bullish(H, L, C, 10, 3.0)
    signals["Ind: SuperTrend Bullish Flip"] = st_bull & (~shb(st_bull, 1))
    psar_bull = _parabolic_sar_bullish(H, L)
    signals["Ind: Parabolic SAR Bullish Flip"] = psar_bull & (~shb(psar_bull, 1))

    tenkan = (_rolling_max(H, 9) + _rolling_min(L, 9)) / 2.0
    kijun = (_rolling_max(H, 26) + _rolling_min(L, 26)) / 2.0
    senkou_a = sh((tenkan + kijun) / 2.0, 26)
    senkou_b = sh((_rolling_max(H, 52) + _rolling_min(L, 52)) / 2.0, 26)
    kumo_top = np.maximum(senkou_a, senkou_b)
    kumo_bull = (C > kumo_top) & (tenkan > kijun) & (senkou_a > senkou_b)
    signals["Ind: Ichimoku Cloud Breakout"] = kumo_bull & (~shb(kumo_bull, 1))

    obv = _obv_series(C, V)
    min_c_15 = _rolling_min(C, 15)
    min_c_prev = sh(_rolling_min(C, 20), 10)
    min_rsi_15 = _rolling_min(rsi14, 15)
    min_rsi_prev = sh(_rolling_min(rsi14, 20), 10)
    min_macd_15 = _rolling_min(macd_line, 15)
    min_macd_prev = sh(_rolling_min(macd_line, 20), 10)
    min_obv_prev = sh(_rolling_min(obv, 20), 10)

    signals["Ind: RSI Bullish Divergence"] = _apply_cooldown(
        (L <= min_c_15 * 1.01) & (min_c_15 < min_c_prev * 0.985) & (rsi14 > min_rsi_prev + 3.0) & is_green & (rsi14 < 50.0),
        10,
    )
    signals["Ind: Hidden Bullish RSI Div"] = _apply_cooldown(
        (C > sma200) & (min_c_15 > min_c_prev * 1.015) & (min_rsi_15 < min_rsi_prev - 3.0) & (rsi14 > sh(rsi14, 1)) & is_green,
        10,
    )
    signals["Ind: MACD Bullish Divergence"] = _apply_cooldown(
        (min_c_15 < min_c_prev * 0.985) & (min_macd_15 > min_macd_prev) & (macd_line > macd_sig) & (sh(macd_line, 1) <= sh(macd_sig, 1)),
        10,
    )
    signals["Ind: OBV Bullish Divergence"] = _apply_cooldown(
        (min_c_15 < min_c_prev * 0.985) & (obv > min_obv_prev) & is_green & (C > sma10),
        10,
    )

    # 3. Chart & Structure Patterns
    pat_names = [
        "Chart: Double Bottom", "Chart: Triple Bottom", "Chart: Inverse Head & Shoulders",
        "Chart: Rounding Bottom", "Chart: Bull Flag", "Chart: Bull Pennant",
        "Chart: Ascending Triangle", "Chart: Symmetrical Triangle (Bull)", "Chart: Falling Wedge",
        "Chart: Cup & Handle", "Chart: High-Tight Flag", "Chart: Flat Base / Darvas Box",
        "Chart: Measured Move Up", "Chart: Island Reversal (Bottom)",
        "Setup: VCP (Minervini)", "Setup: Wyckoff Spring", "Setup: Break of Structure (BOS)",
        "Setup: Bullish Order Block", "Setup: Bullish FVG Fill", "Setup: Breakout & Retest",
        "Setup: Harmonic Gartley/Bat",
    ]
    pats = {pn: np.zeros(n, dtype=bool) for pn in pat_names}

    for i in range(60, n):
        w_low = L[i - 45 : i]
        w_high = H[i - 45 : i]
        if len(w_low) == 45:
            idx1 = int(np.argmin(w_low[:20]))
            idx2 = 22 + int(np.argmin(w_low[22:-2]))
            l1_v, l2_v = w_low[idx1], w_low[idx2]
            if idx2 - idx1 >= 8 and min(l1_v, l2_v) > 0 and abs(l1_v - l2_v) / min(l1_v, l2_v) <= 0.025:
                neck = np.max(w_high[idx1:idx2])
                if neck > max(l1_v, l2_v) * 1.05 and C[i] > neck and C[i - 1] <= neck:
                    pats["Chart: Double Bottom"][i] = True

            p1 = int(np.argmin(w_low[:14]))
            p2 = 15 + int(np.argmin(w_low[15:29]))
            p3 = 30 + int(np.argmin(w_low[30:43]))
            v1, v2, v3 = w_low[p1], w_low[p2], w_low[p3]
            mn_v, mx_v = min(v1, v2, v3), max(v1, v2, v3)
            if mn_v > 0 and (mx_v - mn_v) / mn_v <= 0.03:
                neck3 = np.max(w_high[p1:p3])
                if neck3 > mx_v * 1.04 and C[i] > neck3 and C[i - 1] <= neck3:
                    pats["Chart: Triple Bottom"][i] = True

            ls_i = int(np.argmin(w_low[:14]))
            hd_i = 14 + int(np.argmin(w_low[14:30]))
            rs_i = 30 + int(np.argmin(w_low[30:43]))
            ls_v, hd_v, rs_v = w_low[ls_i], w_low[hd_i], w_low[rs_i]
            if hd_v < ls_v * 0.97 and hd_v < rs_v * 0.97 and min(ls_v, rs_v) > 0 and abs(ls_v - rs_v) / min(ls_v, rs_v) <= 0.04:
                neck_ihs = max(np.max(w_high[ls_i:hd_i]), np.max(w_high[hd_i:rs_i]))
                if neck_ihs > max(ls_v, rs_v) * 1.03 and C[i] > neck_ihs and C[i - 1] <= neck_ihs:
                    pats["Chart: Inverse Head & Shoulders"][i] = True

        if i >= 65:
            rb_c = C[i - 60 : i]
            left_m, mid_m, right_m = np.mean(rb_c[:15]), np.mean(rb_c[20:40]), np.mean(rb_c[45:])
            rim = np.max(H[i - 60 : i - 5])
            if mid_m < left_m * 0.94 and mid_m < right_m * 0.94 and C[i] > rim and C[i - 1] <= rim:
                pats["Chart: Rounding Bottom"][i] = True

            cup_lh = np.max(H[i - 60 : i - 45])
            cup_ml = np.min(L[i - 45 : i - 20])
            cup_rh = np.max(H[i - 20 : i - 8])
            h_l, h_h = np.min(L[i - 8 : i]), np.max(H[i - 8 : i])
            if cup_lh > 0 and cup_ml < cup_lh * 0.88 and abs(cup_rh - cup_lh) / cup_lh <= 0.04 and h_l > (cup_rh + cup_ml) / 2.0:
                cup_rim = max(cup_lh, cup_rh, h_h)
                if C[i] > cup_rim and C[i - 1] <= cup_rim:
                    pats["Chart: Cup & Handle"][i] = True

        pole_low = np.min(L[i - 25 : i - 8])
        pole_high = np.max(H[i - 18 : i - 6])
        if pole_low > 0 and (pole_high - pole_low) / pole_low >= 0.12:
            flag_h, flag_l = np.max(H[i - 8 : i]), np.min(L[i - 8 : i])
            if flag_h <= pole_high * 1.01 and flag_l >= pole_high * 0.90 and C[i - 1] < pole_high and C[i] > flag_h:
                pats["Chart: Bull Flag"][i] = True

        ht_low = np.min(L[i - 55 : i - 15])
        ht_high = np.max(H[i - 30 : i - 10])
        if ht_low > 0 and (ht_high - ht_low) / ht_low >= 0.65:
            c_low, c_high = np.min(L[i - 15 : i]), np.max(H[i - 15 : i])
            if c_low >= ht_high * 0.80 and C[i] > c_high and C[i - 1] <= c_high:
                pats["Chart: High-Tight Flag"][i] = True

        if pole_low > 0 and (pole_high - pole_low) / pole_low >= 0.10:
            r1 = np.max(H[i - 10 : i - 5]) - np.min(L[i - 10 : i - 5])
            r2 = np.max(H[i - 5 : i]) - np.min(L[i - 5 : i])
            if r2 > 0 and r1 > 1.5 * r2 and C[i] > np.max(H[i - 5 : i]) and C[i - 1] <= np.max(H[i - 5 : i]):
                pats["Chart: Bull Pennant"][i] = True

        top_1, top_2 = np.max(H[i - 30 : i - 15]), np.max(H[i - 15 : i])
        bot_1, bot_2 = np.min(L[i - 30 : i - 15]), np.min(L[i - 15 : i])
        if top_1 > 0 and abs(top_1 - top_2) / top_1 <= 0.015 and bot_2 > bot_1 * 1.025:
            res = max(top_1, top_2)
            if C[i] > res and C[i - 1] <= res:
                pats["Chart: Ascending Triangle"][i] = True

        if C[i - 30] > C[i - 60] * 1.05 and top_2 < top_1 * 0.985 and bot_2 > bot_1 * 1.015:
            if C[i] > top_2 and C[i - 1] <= top_2:
                pats["Chart: Symmetrical Triangle (Bull)"][i] = True

        if top_2 < top_1 * 0.96 and bot_2 < bot_1 * 0.99 and (top_1 - bot_1) > 1.3 * (top_2 - bot_2):
            if C[i] > np.max(H[i - 7 : i]) and C[i - 1] <= np.max(H[i - 7 : i]):
                pats["Chart: Falling Wedge"][i] = True

        box_h, box_l = np.max(H[i - 25 : i]), np.min(L[i - 25 : i])
        if box_l > 0 and (box_h - box_l) / box_l <= 0.12 and C[i] > box_h and C[i - 1] <= box_h and V[i] > 1.3 * vol20[i]:
            pats["Chart: Flat Base / Darvas Box"][i] = True

        if pd.notna(sma50[i]) and pd.notna(sma200[i]) and C[i] > sma50[i] and sma50[i] > sma200[i]:
            c1_r = (np.max(H[i - 45 : i - 30]) - np.min(L[i - 45 : i - 30])) / max(1e-6, np.max(H[i - 45 : i - 30]))
            c2_r = (np.max(H[i - 30 : i - 15]) - np.min(L[i - 30 : i - 15])) / max(1e-6, np.max(H[i - 30 : i - 15]))
            c3_r = (np.max(H[i - 10 : i]) - np.min(L[i - 10 : i])) / max(1e-6, np.max(H[i - 10 : i]))
            if c1_r > c2_r * 1.15 and c2_r > c3_r * 1.15 and c3_r <= 0.07:
                piv = np.max(H[i - 10 : i])
                if C[i] > piv and C[i - 1] <= piv and V[i] > 1.3 * vol20[i]:
                    pats["Setup: VCP (Minervini)"][i] = True

        mm_low, mm_high, mm_pb = np.min(L[i - 35 : i - 15]), np.max(H[i - 25 : i - 8]), np.min(L[i - 8 : i])
        if mm_high > mm_low * 1.10 and mm_high > mm_low:
            retrace = (mm_high - mm_pb) / (mm_high - mm_low)
            if 0.30 <= retrace <= 0.65 and C[i] > mm_high and C[i - 1] <= mm_high:
                pats["Chart: Measured Move Up"][i] = True

        for g in range(3, 15):
            if H[i - g] < L[i - g - 1] * 0.99:
                if L[i] > np.max(H[i - g : i]) * 1.005:
                    pats["Chart: Island Reversal (Bottom)"][i] = True
                    break

        sup30 = np.min(L[i - 35 : i - 4])
        if np.min(L[i - 3 : i]) < sup30 * 0.99 and C[i] > sup30 * 1.005 and C[i - 1] <= sup30 * 1.005 and V[i] > 1.2 * vol20[i]:
            pats["Setup: Wyckoff Spring"][i] = True

        if pd.notna(sma50[i - 15]) and C[i - 15] < sma50[i - 15]:
            sw_h = np.max(H[i - 15 : i - 2])
            if C[i] > sw_h and C[i - 1] <= sw_h:
                pats["Setup: Break of Structure (BOS)"][i] = True

        for ob_idx in range(i - 25, i - 5):
            if C[ob_idx] < O[ob_idx] and C[ob_idx + 3] > H[ob_idx] * 1.06:
                if L[i] <= H[ob_idx] and L[i] >= L[ob_idx] * 0.99 and C[i] > O[i]:
                    pats["Setup: Bullish Order Block"][i] = True
                    break

        for k in range(i - 20, i - 3):
            if L[k + 1] > H[k - 1] * 1.01:
                if L[i] <= L[k + 1] and C[i] >= H[k - 1] and C[i] > O[i]:
                    pats["Setup: Bullish FVG Fill"][i] = True
                    break

        prior_res = np.max(H[i - 40 : i - 10])
        if np.max(C[i - 10 : i - 2]) > prior_res * 1.02:
            if prior_res * 0.985 <= L[i] <= prior_res * 1.015 and C[i] > prior_res and C[i] > O[i]:
                pats["Setup: Breakout & Retest"][i] = True

        x_low, a_high = np.min(L[i - 45 : i - 25]), np.max(H[i - 30 : i - 12])
        if a_high > x_low * 1.12:
            d_retrace = (a_high - L[i]) / (a_high - x_low)
            if 0.75 <= d_retrace <= 0.92 and C[i] > O[i] and C[i - 1] < O[i - 1]:
                pats["Setup: Harmonic Gartley/Bat"][i] = True

    for pn, arr in pats.items():
        cd = 15 if pn in ("Chart: Rounding Bottom", "Chart: Cup & Handle", "Chart: High-Tight Flag") else 10
        signals[pn] = _apply_cooldown(arr, cd)

    max_down_vol10 = _rolling_max(np.where(C < sh(C, 1), V, 0.0), 10)
    signals["Setup: Pocket Pivot"] = _apply_cooldown(
        (C > O) & (C > sh(C, 1)) & (V > sh(max_down_vol10, 1)) & (C > sma50) & (C < sma50 * 1.15),
        5,
    )
    signals["Setup: Breakaway Gap (>3% Vol)"] = _apply_cooldown(
        (O > sh(H, 1) * 1.03) & (C > O) & (V > 2.0 * vol20),
        10,
    )

    # 4. Daily Strategies
    signals["Strat: 20-Day High Breakout + Vol"] = _apply_cooldown(
        (C > sh(high20, 1)) & (sh(C, 1) <= sh(high20, 2)) & (V > 1.3 * vol20),
        10,
    )
    signals["Strat: 52-Week High Breakout"] = _apply_cooldown(
        (C > sh(high252, 1)) & (sh(C, 1) <= sh(high252, 2)),
        15,
    )
    signals["Strat: Pullback to 20 EMA (Uptrend)"] = _apply_cooldown(
        in_uptrend & (L <= ema20) & (C > ema20) & is_green & (sh(C, 1) > sh(ema20, 1)),
        7,
    )
    signals["Strat: Pullback to 50 SMA (Uptrend)"] = _apply_cooldown(
        (C > sma200) & (sma50 > sma200) & (L <= sma50 * 1.005) & (C > sma50) & is_green,
        10,
    )
    swing_l = sh(_rolling_min(L, 25), 5)
    swing_h = sh(_rolling_max(H, 20), 2)
    fib_zone = (swing_h > swing_l * 1.10) & (L <= swing_h - 0.382 * (swing_h - swing_l)) & (L >= swing_h - 0.618 * (swing_h - swing_l))
    signals["Strat: Fib 38.2-61.8% Pullback"] = _apply_cooldown((C > sma200) & fib_zone & is_green & (C > sh(C, 1)), 10)
    signals["Strat: Bollinger Lower Bounce"] = _apply_cooldown((C > sma200) & (sh(L, 1) <= sh(bb_dn, 1)) & (C > bb_dn) & is_green, 7)
    signals["Strat: Stage 2 Breakout (150/200)"] = _apply_cooldown(
        (C > sma150) & (sh(C, 1) <= sh(sma150, 1)) & (sma150 > sh(sma150, 20)) & (V > 1.5 * vol20),
        15,
    )
    signals["Strat: Connors RSI(2) Dip"] = _apply_cooldown((C > sma200) & (rsi2 < 10.0) & (C < sma5), 5)

    for k in list(signals.keys()):
        signals[k] = np.nan_to_num(signals[k], nan=False).astype(bool)

    ctx = {
        "O": O, "H": H, "L": L, "C": C, "V": V,
        "ema20": ema20, "sma50": sma50, "sma200": sma200, "ema200": ema200,
        "atr14": atr14, "rsi14": rsi14, "rsi2": rsi2, "macd_hist": macd_hist,
        "vol20": vol20, "st_bull": st_bull,
    }
    return signals, ctx


def analyze_bullish_dataframe(
    df: pd.DataFrame,
    lookback_days: int = 5,
    symbol: str = "",
    timeframe: str = "1d",
) -> Dict[str, Any]:
    """Analyze an OHLCV DataFrame for active/recent bullish setups, confluence score, and trade plan."""
    if df is None or df.empty or len(df) < 65:
        return {"symbol": symbol, "error": "Insufficient OHLCV history (need at least 65 bars)."}

    tf = (timeframe or "1d").lower()
    if tf not in BULLISH_TIMEFRAMES:
        tf = "1d"
    is_intraday = bool(BULLISH_TIMEFRAMES[tf]["intraday"])

    df = df[~df.index.duplicated(keep="last")].sort_index().copy()
    signals, ctx = detect_all_patterns(df)
    bench = _benchmark_lookup()
    n = len(df)
    dates: List[str] = []
    chart_times: List[Any] = []
    for dt in df.index:
        ts = pd.Timestamp(dt)
        if is_intraday:
            if ts.tzinfo is None:
                ts = ts.tz_localize("America/New_York")
            else:
                ts = ts.tz_convert("America/New_York")
            dates.append(ts.strftime("%Y-%m-%d %H:%M"))
            chart_times.append(int(ts.timestamp()))
        else:
            d_str = ts.strftime("%Y-%m-%d")
            dates.append(d_str)
            chart_times.append(d_str)

    lb = max(1, min(int(lookback_days), 20))
    active_signals: List[Dict[str, Any]] = []
    timeline: List[Dict[str, Any]] = []

    for pat_name, mask in signals.items():
        pts = np.flatnonzero(mask)
        if len(pts) == 0:
            continue
        binfo = bench.get(pat_name, {})
        cat = binfo.get("category") or pat_name.split(":")[0].strip()
        wr20 = float(binfo.get("winrate_20d", 55.0))
        wr10 = float(binfo.get("winrate_10d", 54.0))
        wr5 = float(binfo.get("winrate_5d", 52.0))
        avg20 = float(binfo.get("avg_ret_20d", 1.5))
        pf20 = float(binfo.get("pf_20d", 1.4))
        edge20 = float(binfo.get("edge_vs_random_20d", 1.5))

        for p in pts:
            bars_ago = (n - 1) - int(p)
            item = {
                "pattern": pat_name,
                "category": cat,
                "trigger_date": dates[int(p)],
                "chart_time": chart_times[int(p)],
                "bars_ago": bars_ago,
                "trigger_close": round(float(ctx["C"][int(p)]), 2),
                "winrate_5d": wr5,
                "winrate_10d": wr10,
                "winrate_20d": wr20,
                "avg_ret_20d": avg20,
                "pf_20d": pf20,
                "edge_vs_random_20d": edge20,
                "description": PATTERN_DESCRIPTIONS.get(pat_name, "Rule-based bullish technical signal."),
            }
            if bars_ago < lb:
                active_signals.append(item)
            if bars_ago < 30:
                timeline.append(item)

    # Sort active signals by empirical 20d winrate descending, then recency
    active_signals.sort(key=lambda x: (-x["winrate_20d"], x["bars_ago"]))
    timeline.sort(key=lambda x: (x["bars_ago"], -x["winrate_20d"]))

    # Trend context at latest bar
    last_c = float(ctx["C"][-1])
    last_ema20 = float(ctx["ema20"][-1]) if pd.notna(ctx["ema20"][-1]) else None
    last_sma50 = float(ctx["sma50"][-1]) if pd.notna(ctx["sma50"][-1]) else None
    last_sma200 = float(ctx["sma200"][-1]) if pd.notna(ctx["sma200"][-1]) else None
    last_atr = float(ctx["atr14"][-1]) if pd.notna(ctx["atr14"][-1]) else last_c * 0.02
    last_rsi14 = float(ctx["rsi14"][-1]) if pd.notna(ctx["rsi14"][-1]) else None
    last_rsi2 = float(ctx["rsi2"][-1]) if pd.notna(ctx["rsi2"][-1]) else None
    last_macd_h = float(ctx["macd_hist"][-1]) if pd.notna(ctx["macd_hist"][-1]) else None
    last_vol20 = float(ctx["vol20"][-1]) if pd.notna(ctx["vol20"][-1]) else None
    rel_vol = round(float(ctx["V"][-1]) / last_vol20, 2) if last_vol20 and last_vol20 > 0 else None
    st_bull_now = bool(ctx["st_bull"][-1])

    above_sma50 = (last_c > last_sma50) if last_sma50 is not None else None
    above_sma200 = (last_c > last_sma200) if last_sma200 is not None else None

    # Confluence score (0 - 100)
    score = 0.0
    if active_signals:
        best = active_signals[0]
        # Base from top signal's empirical 20d win rate (50%->28pts, 61%->55pts)
        score += min(55.0, max(20.0, (best["winrate_20d"] - 45.0) * 3.0))
        # Bonus for multiple independent signals firing within window
        unique_cats = len({s["category"] for s in active_signals})
        score += min(18.0, max(0, len(active_signals) - 1) * 5.0 + max(0, unique_cats - 1) * 4.0)
        if best["bars_ago"] == 0:
            score += 7.0
    if st_bull_now:
        score += 8.0
    if above_sma50:
        score += 6.0
    if above_sma200:
        score += 6.0
    score_int = int(min(100, round(score)))

    if active_signals and score_int >= 72:
        verdict = "HIGH CONVICTION"
    elif active_signals and score_int >= 50:
        verdict = "BULLISH SETUP"
    elif active_signals or (st_bull_now and above_sma50):
        verdict = "WATCH / FORMING"
    else:
        verdict = "NO ACTIVE SIGNAL"

    # Trade Plan (ATR + 10-day swing low stop)
    swing_low_10 = float(np.min(ctx["L"][-10:]))
    atr_stop = last_c - 1.5 * last_atr
    stop_loss = round(max(atr_stop, swing_low_10 * 0.995) if swing_low_10 * 0.995 < last_c * 0.985 else atr_stop, 2)
    risk = max(last_c - stop_loss, last_c * 0.015)
    target_1 = round(last_c + 1.5 * risk, 2)
    target_2 = round(last_c + 2.5 * risk, 2)
    risk_pct = round((risk / last_c) * 100.0, 2)

    # Chart series (last 180 bars)
    c_start = max(0, n - 180)
    candles = []
    ema20_series = []
    sma50_series = []
    sma200_series = []
    for idx in range(c_start, n):
        t_key = chart_times[idx]
        candles.append({
            "time": t_key,
            "open": round(float(ctx["O"][idx]), 2),
            "high": round(float(ctx["H"][idx]), 2),
            "low": round(float(ctx["L"][idx]), 2),
            "close": round(float(ctx["C"][idx]), 2),
            "volume": int(ctx["V"][idx]),
        })
        if pd.notna(ctx["ema20"][idx]):
            ema20_series.append({"time": t_key, "value": round(float(ctx["ema20"][idx]), 2)})
        if pd.notna(ctx["sma50"][idx]):
            sma50_series.append({"time": t_key, "value": round(float(ctx["sma50"][idx]), 2)})
        if pd.notna(ctx["sma200"][idx]):
            sma200_series.append({"time": t_key, "value": round(float(ctx["sma200"][idx]), 2)})

    # Chart markers (last 90 bars, pick best signal per bar so markers don't stack)
    best_by_time: Dict[Any, Dict[str, Any]] = {}
    for item in timeline:
        if item["bars_ago"] <= 90:
            ct = item["chart_time"]
            if ct not in best_by_time or item["winrate_20d"] > best_by_time[ct]["winrate_20d"]:
                best_by_time[ct] = item
    markers = []
    for ct in sorted(best_by_time.keys()):
        it = best_by_time[ct]
        short_lbl = it["pattern"].split(":", 1)[-1].strip()
        if len(short_lbl) > 18:
            short_lbl = short_lbl[:17] + "…"
        markers.append({
            "time": ct,
            "position": "belowBar",
            "color": "#10b981" if it["winrate_20d"] >= 58 else "#38bdf8",
            "shape": "arrowUp",
            "text": f"{short_lbl} ({it['winrate_20d']:.0f}%)",
        })

    return {
        "symbol": symbol.upper(),
        "timeframe": tf,
        "timeframe_label": BULLISH_TIMEFRAMES[tf]["label"],
        "intraday": is_intraday,
        "as_of": dates[-1],
        "bars_analyzed": n,
        "lookback_days": lb,
        "confluence_score": score_int,
        "verdict": verdict,
        "active_count": len(active_signals),
        "top_signal": active_signals[0] if active_signals else None,
        "active_signals": active_signals,
        "recent_timeline": timeline[:25],
        "trend": {
            "price": round(last_c, 2),
            "ema20": round(last_ema20, 2) if last_ema20 is not None else None,
            "sma50": round(last_sma50, 2) if last_sma50 is not None else None,
            "sma200": round(last_sma200, 2) if last_sma200 is not None else None,
            "rsi14": round(last_rsi14, 2) if last_rsi14 is not None else None,
            "rsi2": round(last_rsi2, 2) if last_rsi2 is not None else None,
            "macd_hist": round(last_macd_h, 3) if last_macd_h is not None else None,
            "supertrend_bullish": st_bull_now,
            "rel_vol_ratio": rel_vol,
            "above_sma50": above_sma50,
            "above_sma200": above_sma200,
        },
        "trade_plan": {
            "entry_ref": round(last_c, 2),
            "stop_loss": stop_loss,
            "target_1": target_1,
            "target_2": target_2,
            "risk_pct": risk_pct,
            "rr_ratio": 2.5,
            "atr14": round(last_atr, 2),
        },
        "candles": candles,
        "ema20_series": ema20_series,
        "sma50_series": sma50_series,
        "sma200_series": sma200_series,
        "markers": markers,
    }


BULLISH_TIMEFRAMES: Dict[str, Dict[str, Any]] = {
    "15m": {"label": "15m", "period": "1mo", "yf_interval": "15m", "resample": None, "intraday": True},
    "1h": {"label": "1h", "period": "3mo", "yf_interval": "60m", "resample": None, "intraday": True},
    "4h": {"label": "4h", "period": "6mo", "yf_interval": "60m", "resample": "4h", "intraday": True},
    "1d": {"label": "1D", "period": "2y", "yf_interval": "1d", "resample": None, "intraday": False},
    "1w": {"label": "1W", "period": "5y", "yf_interval": "1wk", "resample": None, "intraday": False},
}


def fetch_stock_ohlcv(symbol: str, period: str = "2y", timeframe: str = "1d") -> Optional[pd.DataFrame]:
    sym = symbol.strip().upper().replace("/", "-").replace(".", "-")
    tf = (timeframe or "1d").lower()
    spec = BULLISH_TIMEFRAMES.get(tf, BULLISH_TIMEFRAMES["1d"])
    cache_key = f"{sym}:{tf}"
    now = time.time()
    ttl = 180 if spec["intraday"] else 600
    with _OHLCV_LOCK:
        cached = _OHLCV_CACHE.get(cache_key)
        if cached and now - cached[0] < ttl:
            return cached[1]
    try:
        hist = yf.Ticker(sym).history(
            period=spec["period"] if tf in BULLISH_TIMEFRAMES else period,
            interval=spec["yf_interval"],
            auto_adjust=True,
        )
        if hist is None or hist.empty:
            return None
        hist = hist[["Open", "High", "Low", "Close", "Volume"]].dropna()
        if spec["resample"] == "4h":
            hist = (
                hist.resample("4h")
                .agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
                .dropna()
            )
        hist = hist[~hist.index.duplicated(keep="last")].sort_index()
        with _OHLCV_LOCK:
            while len(_OHLCV_CACHE) >= _MAX_OHLCV_CACHE:
                oldest = next(iter(_OHLCV_CACHE))
                _OHLCV_CACHE.pop(oldest, None)
            _OHLCV_CACHE[cache_key] = (now, hist)
        return hist
    except Exception as exc:
        logger.debug("Failed fetching OHLCV for %s (%s): %s", sym, tf, exc)
        return None


def analyze_bullish_symbol(symbol: str, lookback_days: int = 5, timeframe: str = "1d") -> Dict[str, Any]:
    sym = symbol.strip().upper()
    tf = (timeframe or "1d").lower()
    if tf not in BULLISH_TIMEFRAMES:
        tf = "1d"
    df = fetch_stock_ohlcv(sym, timeframe=tf)
    if df is None:
        return {"symbol": sym, "error": f"Could not load market data for {sym} ({tf})."}
    return analyze_bullish_dataframe(df, lookback_days=lookback_days, symbol=sym, timeframe=tf)


def screen_bullish_basket(tickers: List[str], lookback_days: int = 5) -> List[Dict[str, Any]]:
    clean = [t.strip().upper() for t in tickers if t.strip()][:30]
    rows: List[Dict[str, Any]] = []

    def _run_one(sym: str) -> Dict[str, Any]:
        res = analyze_bullish_symbol(sym, lookback_days=lookback_days)
        if res.get("error"):
            return {"symbol": sym, "error": res["error"], "confluence_score": -1}
        top = res.get("top_signal")
        tr = res["trend"]
        tp = res["trade_plan"]
        return {
            "symbol": res["symbol"],
            "as_of": res["as_of"],
            "price": tr["price"],
            "verdict": res["verdict"],
            "confluence_score": res["confluence_score"],
            "active_count": res["active_count"],
            "top_pattern": top["pattern"] if top else None,
            "top_bars_ago": top["bars_ago"] if top else None,
            "top_winrate_20d": top["winrate_20d"] if top else None,
            "top_avg_ret_20d": top["avg_ret_20d"] if top else None,
            "top_pf_20d": top["pf_20d"] if top else None,
            "supertrend_bullish": tr["supertrend_bullish"],
            "rsi14": tr["rsi14"],
            "rel_vol_ratio": tr["rel_vol_ratio"],
            "above_sma50": tr["above_sma50"],
            "above_sma200": tr["above_sma200"],
            "stop_loss": tp["stop_loss"],
            "target_2": tp["target_2"],
            "active_patterns_list": [s["pattern"] for s in res["active_signals"][:4]],
        }

    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(_run_one, s) for s in clean]
        for fut in as_completed(futs):
            rows.append(fut.result())

    rows.sort(key=lambda r: (r.get("confluence_score", -1), r.get("top_winrate_20d") or 0.0), reverse=True)
    return rows


def get_pattern_leaderboard() -> Dict[str, Any]:
    data = load_benchmark_data()
    enriched = []
    for p in data.get("patterns", []):
        row = dict(p)
        row["description"] = PATTERN_DESCRIPTIONS.get(p["name"], "")
        enriched.append(row)
    return {"summary": data.get("summary", {}), "patterns": enriched}
