"""Pro Chart Terminal Engine (Free TradingView-Grade Data, Unlimited Indicators, Real Volume, Earnings & News).

Fetches multi-timeframe OHLCV + real volume from Yahoo Finance, computes all major overlay
and oscillator indicators (EMAs, SMAs, Bollinger Bands, VWAP, SuperTrend, Parabolic SAR,
Ichimoku Cloud, RSI, MACD, Stochastic, ADX/DMI, ATR, OBV), maps historical & upcoming
earnings dates as chart markers, and attaches live ticker news & financial statement health.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

from .macro_news import _classify_headline, _extract_news_items
from .market_data import NY_TZ, enrich_ticker

_TF_CONFIG: Dict[str, Tuple[str, str, bool]] = {
    "1m": ("5d", "1m", True),
    "3m": ("5d", "1m", True),    # Resampled from 1m into 3m bars
    "5m": ("1mo", "5m", True),
    "15m": ("1mo", "15m", True),
    "30m": ("1mo", "30m", True),
    "1h": ("3mo", "1h", True),
    "2h": ("6mo", "1h", True),   # Resampled from 1h into 2h bars
    "4h": ("6mo", "1h", True),   # Resampled from 1h into 4h bars
    "1d": ("2y", "1d", False),
    "1w": ("5y", "1wk", False),
    "1mo": ("10y", "1mo", False),
}

_RESAMPLE_RULE: Dict[str, str] = {"3m": "3min", "2h": "2h", "4h": "4h"}


def _clean_num(val: Any, decimals: int = 2) -> Optional[float]:
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, decimals)
    except Exception:
        return None


def _series_to_points(times: List[Any], series: pd.Series, decimals: int = 2) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for t, val in zip(times, series.tolist()):
        v = _clean_num(val, decimals)
        if v is not None:
            out.append({"time": t, "value": v})
    return out


def _compute_parabolic_sar(df: pd.DataFrame, step: float = 0.02, max_step: float = 0.2) -> pd.Series:
    high = df["High"].astype(float).values
    low = df["Low"].astype(float).values
    close = df["Close"].astype(float).values
    n = len(df)
    if n < 3:
        return pd.Series(np.nan, index=df.index)
    sar = np.zeros(n)
    bull = True
    af = step
    ep = high[0]
    sar[0] = low[0]
    for i in range(1, n):
        sar[i] = sar[i - 1] + af * (ep - sar[i - 1])
        if bull:
            if i >= 2:
                sar[i] = min(sar[i], low[i - 1], low[i - 2])
            if low[i] < sar[i]:
                bull = False
                sar[i] = ep
                ep = low[i]
                af = step
            else:
                if high[i] > ep:
                    ep = high[i]
                    af = min(max_step, af + step)
        else:
            if i >= 2:
                sar[i] = max(sar[i], high[i - 1], high[i - 2])
            if high[i] > sar[i]:
                bull = True
                sar[i] = ep
                ep = high[i]
                af = step
            else:
                if low[i] < ep:
                    ep = low[i]
                    af = min(max_step, af + step)
    return pd.Series(sar, index=df.index)


def _compute_supertrend(df: pd.DataFrame, period: int = 10, mult: float = 3.0) -> Tuple[pd.Series, pd.Series]:
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    close = df["Close"].astype(float)
    prev_c = close.shift(1)
    tr = pd.concat([high - low, (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    hl2 = (high + low) / 2.0
    upper_basic = hl2 + mult * atr
    lower_basic = hl2 - mult * atr

    n = len(df)
    upper = upper_basic.copy()
    lower = lower_basic.copy()
    st = pd.Series(np.nan, index=df.index)
    dir_bull = pd.Series(True, index=df.index)

    for i in range(1, n):
        if pd.isna(atr.iloc[i]):
            continue
        if upper_basic.iloc[i] < upper.iloc[i - 1] or close.iloc[i - 1] > upper.iloc[i - 1]:
            upper.iloc[i] = upper_basic.iloc[i]
        else:
            upper.iloc[i] = upper.iloc[i - 1]

        if lower_basic.iloc[i] > lower.iloc[i - 1] or close.iloc[i - 1] < lower.iloc[i - 1]:
            lower.iloc[i] = lower_basic.iloc[i]
        else:
            lower.iloc[i] = lower.iloc[i - 1]

        prev_dir = bool(dir_bull.iloc[i - 1])
        if prev_dir and close.iloc[i] < lower.iloc[i]:
            dir_bull.iloc[i] = False
            st.iloc[i] = upper.iloc[i]
        elif (not prev_dir) and close.iloc[i] > upper.iloc[i]:
            dir_bull.iloc[i] = True
            st.iloc[i] = lower.iloc[i]
        else:
            dir_bull.iloc[i] = prev_dir
            st.iloc[i] = lower.iloc[i] if prev_dir else upper.iloc[i]
    return st, dir_bull


def build_terminal_chart_payload(symbol: str, timeframe: str = "1d") -> Dict[str, Any]:
    """Fetch complete OHLCV, real volume, all overlays & oscillators, earnings markers & news."""
    sym = symbol.strip().upper().replace(".", "-")
    tf_key = timeframe.lower() if timeframe.lower() in _TF_CONFIG else "1d"
    period, interval, is_intraday = _TF_CONFIG[tf_key]

    tk = yf.Ticker(sym)
    hist = tk.history(period=period, interval=interval, auto_adjust=False)
    if hist is None or hist.empty or len(hist) < 5:
        return {"symbol": symbol.upper(), "error": f"No OHLCV data available for {symbol.upper()} ({tf_key})."}

    df = hist.dropna(subset=["Open", "High", "Low", "Close"]).copy()
    if "Volume" not in df.columns:
        df["Volume"] = 0
    df["Volume"] = df["Volume"].fillna(0)

    if tf_key in _RESAMPLE_RULE:
        df = df.resample(_RESAMPLE_RULE[tf_key]).agg({
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }).dropna(subset=["Open", "Close"])

    # Build deduplicated ascending time axis
    if df.index.tz is None:
        df.index = df.index.tz_localize(NY_TZ)
    else:
        df.index = df.index.tz_convert(NY_TZ)

    if is_intraday:
        df["_tkey"] = [int(ts.timestamp()) for ts in df.index]
    else:
        df["_tkey"] = [ts.strftime("%Y-%m-%d") for ts in df.index]
    df = df[~df["_tkey"].duplicated(keep="last")].copy()
    times = df["_tkey"].tolist()

    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    open_s = df["Open"].astype(float)
    vol = df["Volume"].astype(float)

    # Candles & Real Volume Bars
    candles: List[Dict[str, Any]] = []
    volume_bars: List[Dict[str, Any]] = []
    for t, o, h, l, c, v in zip(times, open_s, high, low, close, vol):
        co, ch, cl, cc = _clean_num(o), _clean_num(h), _clean_num(l), _clean_num(c)
        if None in (co, ch, cl, cc):
            continue
        is_up = cc >= co
        candles.append({"time": t, "open": co, "high": ch, "low": cl, "close": cc})
        volume_bars.append({
            "time": t,
            "value": int(v),
            "color": "rgba(16, 185, 129, 0.52)" if is_up else "rgba(244, 63, 94, 0.52)",
        })

    # === Overlays ===
    ema9 = close.ewm(span=9, adjust=False).mean()
    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()
    ema200 = close.ewm(span=200, adjust=False).mean()
    sma50 = close.rolling(50, min_periods=10).mean()
    sma200 = close.rolling(200, min_periods=25).mean()

    bb_mid = close.rolling(20, min_periods=5).mean()
    bb_std = close.rolling(20, min_periods=5).std()
    bb_up = bb_mid + 2.0 * bb_std
    bb_dn = bb_mid - 2.0 * bb_std

    tp_s = (high + low + close) / 3.0
    cum_vol = vol.replace(0, np.nan).ffill().fillna(1.0)
    vwap = (tp_s * vol).cumsum() / vol.cumsum().replace(0, np.nan)
    vol_ma20 = vol.rolling(20, min_periods=3).mean()

    st_vals, _ = _compute_supertrend(df, 10, 3.0)
    psar_vals = _compute_parabolic_sar(df)

    # Ichimoku Tenkan (9) & Kijun (26) + Span A/B
    tenkan = (high.rolling(9, min_periods=3).max() + low.rolling(9, min_periods=3).min()) / 2.0
    kijun = (high.rolling(26, min_periods=5).max() + low.rolling(26, min_periods=5).min()) / 2.0
    span_a = (tenkan + kijun) / 2.0
    span_b = (high.rolling(52, min_periods=10).max() + low.rolling(52, min_periods=10).min()) / 2.0

    # === Oscillators ===
    # RSI (14)
    delta = close.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / 14.0, adjust=False, min_periods=10).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / 14.0, adjust=False, min_periods=10).mean()
    rsi14 = 100.0 - (100.0 / (1.0 + gain / loss.replace(0.0, np.nan)))

    # MACD (12, 26, 9)
    macd_line = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    macd_sig = macd_line.ewm(span=9, adjust=False).mean()
    macd_hist = macd_line - macd_sig
    macd_hist_pts = []
    for t, val in zip(times, macd_hist.tolist()):
        v = _clean_num(val, 3)
        if v is not None:
            macd_hist_pts.append({"time": t, "value": v, "color": "rgba(16,185,129,0.65)" if v >= 0 else "rgba(244,63,94,0.65)"})

    # Stochastic (14, 3)
    low14 = low.rolling(14, min_periods=5).min()
    high14 = high.rolling(14, min_periods=5).max()
    stoch_k = ((close - low14) / (high14 - low14).replace(0.0, np.nan)) * 100.0
    stoch_d = stoch_k.rolling(3, min_periods=1).mean()

    # ADX / DI+ / DI- (14)
    prev_c = close.shift(1)
    tr = pd.concat([high - low, (high - prev_c).abs(), (low - prev_c).abs()], axis=1).max(axis=1)
    atr14 = tr.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=10).mean()
    up_m = high.diff()
    dn_m = -low.diff()
    pdm = pd.Series(np.where((up_m > dn_m) & (up_m > 0), up_m, 0.0), index=df.index)
    mdm = pd.Series(np.where((dn_m > up_m) & (dn_m > 0), dn_m, 0.0), index=df.index)
    di_p = 100.0 * (pdm.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=10).mean() / atr14.replace(0, np.nan))
    di_m = 100.0 * (mdm.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=10).mean() / atr14.replace(0, np.nan))
    dx = 100.0 * ((di_p - di_m).abs() / (di_p + di_m).replace(0, np.nan))
    adx14 = dx.ewm(alpha=1.0 / 14.0, adjust=False, min_periods=10).mean()

    # OBV
    obv = (np.sign(close.diff().fillna(0.0)) * vol).cumsum()

    # Enrich company financial stats, past/upcoming earnings markers & news
    enr = None
    try:
        enr = enrich_ticker(symbol.strip().upper(), include_chart=False)
    except Exception:
        enr = None

    # Earnings Markers mapped onto nearest bar time (for daily/weekly views)
    markers: List[Dict[str, Any]] = []
    if not is_intraday and times:
        try:
            ed_df = tk.get_earnings_dates(limit=12)
            if ed_df is not None and not ed_df.empty:
                for dt_idx, row in ed_df.iterrows():
                    dt_str = (dt_idx.tz_convert(NY_TZ) if dt_idx.tzinfo else dt_idx.tz_localize(NY_TZ)).strftime("%Y-%m-%d")
                    match_t = next((t for t in times if str(t) >= dt_str), None)
                    if not match_t:
                        continue
                    rep = _clean_num(row.get("Reported EPS"), 2)
                    est = _clean_num(row.get("EPS Estimate"), 2)
                    surp = _clean_num(row.get("Surprise(%)"), 1)
                    if rep is not None and est is not None:
                        beat = rep >= est
                        markers.append({
                            "time": match_t,
                            "position": "belowBar" if beat else "aboveBar",
                            "color": "#10b981" if beat else "#f43f5e",
                            "shape": "arrowUp" if beat else "arrowDown",
                            "text": f"E {'Beat' if beat else 'Miss'} {surp:+.1f}%" if surp is not None else "E",
                        })
                    else:
                        markers.append({
                            "time": match_t,
                            "position": "aboveBar",
                            "color": "#38bdf8",
                            "shape": "circle",
                            "text": "Next E",
                        })
                markers.sort(key=lambda m: str(m["time"]))
        except Exception:
            pass

    # News headlines for this ticker
    raw_news = _extract_news_items(sym, max_items=8)
    news_list = []
    for item in raw_news:
        topic, sent_lbl, _ = _classify_headline(item["title"])
        news_list.append({**item, "topic": topic, "sentiment": sent_lbl})

    live_px = float(close.iloc[-1])
    prev_px = float(close.iloc[-2]) if len(close) >= 2 else live_px
    chg = round(live_px - prev_px, 2)
    chg_pct = round(((live_px - prev_px) / prev_px) * 100.0, 2) if prev_px else 0.0
    cur_atr = _clean_num(atr14.iloc[-1], 2) or round(live_px * 0.025, 2)
    sugg_sl = round(max(0.01, live_px - 2.0 * cur_atr), 2)
    sugg_tp = round(live_px + 3.0 * (live_px - sugg_sl), 2)

    return {
        "symbol": symbol.strip().upper(),
        "company_name": (enr or {}).get("company_name") or symbol.strip().upper(),
        "exchange": (enr or {}).get("exchange") or "US",
        "sector": (enr or {}).get("sector") or "",
        "timeframe": tf_key,
        "is_intraday": is_intraday,
        "live_price": round(live_px, 2),
        "change": chg,
        "change_pct": chg_pct,
        "latest_volume": int(vol.iloc[-1]),
        "avg_volume_20": int(vol_ma20.iloc[-1]) if pd.notna(vol_ma20.iloc[-1]) else int(vol.mean()),
        "suggested_3to1": {"entry": round(live_px, 2), "stop_loss": sugg_sl, "take_profit": sugg_tp, "atr14": cur_atr},
        "candles": candles,
        "volume": volume_bars,
        "markers": markers,
        "overlays": {
            "ema9": _series_to_points(times, ema9),
            "ema20": _series_to_points(times, ema20),
            "ema50": _series_to_points(times, ema50),
            "ema200": _series_to_points(times, ema200),
            "sma50": _series_to_points(times, sma50),
            "sma200": _series_to_points(times, sma200),
            "bb_upper": _series_to_points(times, bb_up),
            "bb_middle": _series_to_points(times, bb_mid),
            "bb_lower": _series_to_points(times, bb_dn),
            "vwap": _series_to_points(times, vwap),
            "supertrend": _series_to_points(times, st_vals),
            "psar": _series_to_points(times, psar_vals),
            "ichimoku_tenkan": _series_to_points(times, tenkan),
            "ichimoku_kijun": _series_to_points(times, kijun),
            "ichimoku_span_a": _series_to_points(times, span_a),
            "ichimoku_span_b": _series_to_points(times, span_b),
            "vol_ma20": _series_to_points(times, vol_ma20, decimals=0),
        },
        "oscillators": {
            "rsi14": _series_to_points(times, rsi14),
            "macd_line": _series_to_points(times, macd_line, 3),
            "macd_signal": _series_to_points(times, macd_sig, 3),
            "macd_hist": macd_hist_pts,
            "stoch_k": _series_to_points(times, stoch_k),
            "stoch_d": _series_to_points(times, stoch_d),
            "adx14": _series_to_points(times, adx14),
            "di_plus": _series_to_points(times, di_p),
            "di_minus": _series_to_points(times, di_m),
            "atr14": _series_to_points(times, atr14),
            "obv": _series_to_points(times, obv, decimals=0),
        },
        "financials": {
            "market_cap": (enr or {}).get("market_cap"),
            "pe_ratio": (enr or {}).get("pe_ratio"),
            "forward_pe": (enr or {}).get("forward_pe"),
            "revenue_growth": (enr or {}).get("revenue_growth"),
            "operating_margin": (enr or {}).get("operating_margin"),
            "gross_margin": (enr or {}).get("gross_margin"),
            "free_cash_flow": (enr or {}).get("free_cash_flow"),
            "fin_score": (enr or {}).get("fin_score"),
            "beat_rate_pct": (enr or {}).get("beat_rate_pct"),
            "fin_opinion": (enr or {}).get("fin_opinion"),
            "vol_2d_vs_prior3d": (enr or {}).get("vol_2d_vs_prior3d"),
            "up_vol_surge": (enr or {}).get("up_vol_surge"),
            "short_float": (enr or {}).get("short_float"),
            "target_mean_price": (enr or {}).get("target_mean_price"),
            "past_earnings": (enr or {}).get("past_earnings") or [],
        },
        "news": news_list,
    }
