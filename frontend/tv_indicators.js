/* TradingView-Grade Client-Side Technical Indicator Engine & Schema Registry */

(function () {
  const SWATCHES = [
    "#0a84ff", "#64d2ff", "#30d158", "#ff9f0a",
    "#ff453a", "#bf5af2", "#ffd60a", "#ffffff",
    "#ff6482", "#5e5ce6", "#34d399", "#94a3b8",
  ];

  const CATALOG = {
    ema: {
      type: "ema", name: "Exponential Moving Average", shortName: "EMA", pane: "overlay",
      desc: "Weighted moving average giving greater weight to recent candles.",
      defaultParams: { length: 20, source: "close", offset: 0 },
      paramDefs: [
        { key: "length", label: "Length", type: "int", min: 1, max: 500, step: 1 },
        { key: "source", label: "Source", type: "select", options: ["close", "open", "high", "low", "hl2", "hlc3", "ohlc4"] },
        { key: "offset", label: "Offset", type: "int", min: -50, max: 50, step: 1 },
      ],
      defaultStyle: { color: "#ff9f0a", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "Line Color" },
      ],
    },
    sma: {
      type: "sma", name: "Simple Moving Average", shortName: "SMA", pane: "overlay",
      desc: "Arithmetic mean over the selected number of bars.",
      defaultParams: { length: 50, source: "close", offset: 0 },
      paramDefs: [
        { key: "length", label: "Length", type: "int", min: 1, max: 500, step: 1 },
        { key: "source", label: "Source", type: "select", options: ["close", "open", "high", "low", "hl2", "hlc3", "ohlc4"] },
        { key: "offset", label: "Offset", type: "int", min: -50, max: 50, step: 1 },
      ],
      defaultStyle: { color: "#0a84ff", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "Line Color" },
      ],
    },
    wma: {
      type: "wma", name: "Weighted Moving Average", shortName: "WMA", pane: "overlay",
      desc: "Linearly weighted moving average emphasizing recent closes.",
      defaultParams: { length: 21, source: "close", offset: 0 },
      paramDefs: [
        { key: "length", label: "Length", type: "int", min: 1, max: 500, step: 1 },
        { key: "source", label: "Source", type: "select", options: ["close", "open", "high", "low", "hl2", "hlc3"] },
        { key: "offset", label: "Offset", type: "int", min: -50, max: 50, step: 1 },
      ],
      defaultStyle: { color: "#64d2ff", lineWidth: 2, lineStyle: 0 },
      styleDefs: [{ key: "color", label: "Line Color" }],
    },
    bb: {
      type: "bb", name: "Bollinger Bands", shortName: "BB", pane: "overlay",
      desc: "SMA basis line with upper/lower standard deviation volatility bands.",
      defaultParams: { length: 20, mult: 2.0, source: "close" },
      paramDefs: [
        { key: "length", label: "Length", type: "int", min: 2, max: 200, step: 1 },
        { key: "mult", label: "StdDev Multiplier", type: "float", min: 0.5, max: 6.0, step: 0.1 },
        { key: "source", label: "Source", type: "select", options: ["close", "hl2", "hlc3"] },
      ],
      defaultStyle: { color: "#5e5ce6", color2: "#ff9f0a", color3: "#5e5ce6", lineWidth: 1, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "Upper Band" },
        { key: "color2", label: "Basis (Mid)" },
        { key: "color3", label: "Lower Band" },
      ],
    },
    donchian: {
      type: "donchian", name: "Donchian Channels", shortName: "DC", pane: "overlay",
      desc: "N-period breakout channel tracking highest high and lowest low.",
      defaultParams: { length: 20 },
      paramDefs: [{ key: "length", label: "Length", type: "int", min: 2, max: 200, step: 1 }],
      defaultStyle: { color: "#30d158", color2: "#94a3b8", color3: "#ff453a", lineWidth: 1, lineStyle: 2 },
      styleDefs: [
        { key: "color", label: "Upper Channel" },
        { key: "color2", label: "Mid Basis" },
        { key: "color3", label: "Lower Channel" },
      ],
    },
    vwap: {
      type: "vwap", name: "VWAP (Volume Weighted Avg)", shortName: "VWAP", pane: "overlay",
      desc: "Session-anchored institutional fair value with optional +/- StDev bands.",
      defaultParams: { showBands: false, bandMult: 1.5 },
      paramDefs: [
        { key: "showBands", label: "Show StDev Bands", type: "bool" },
        { key: "bandMult", label: "Band StDev Mult", type: "float", min: 0.5, max: 4.0, step: 0.1 },
      ],
      defaultStyle: { color: "#ffd60a", color2: "#64d2ff", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "VWAP Line" },
        { key: "color2", label: "StDev Bands" },
      ],
    },
    supertrend: {
      type: "supertrend", name: "SuperTrend", shortName: "SuperTrend", pane: "overlay",
      desc: "ATR trailing trend-flip indicator with separate bullish & bearish colors.",
      defaultParams: { atrPeriod: 10, mult: 3.0 },
      paramDefs: [
        { key: "atrPeriod", label: "ATR Length", type: "int", min: 1, max: 100, step: 1 },
        { key: "mult", label: "Factor / Multiplier", type: "float", min: 0.5, max: 10.0, step: 0.1 },
      ],
      defaultStyle: { color: "#30d158", color2: "#ff453a", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "Up Trend (Bull)" },
        { key: "color2", label: "Down Trend (Bear)" },
      ],
    },
    psar: {
      type: "psar", name: "Parabolic SAR", shortName: "SAR", pane: "overlay",
      desc: "Stop-and-reverse trailing dot system accelerating with trend.",
      defaultParams: { step: 0.02, maxStep: 0.2 },
      paramDefs: [
        { key: "step", label: "Start / Increment", type: "float", min: 0.005, max: 0.2, step: 0.005 },
        { key: "maxStep", label: "Max Value", type: "float", min: 0.05, max: 1.0, step: 0.05 },
      ],
      defaultStyle: { color: "#ff6482", lineWidth: 2, lineStyle: 3 },
      styleDefs: [{ key: "color", label: "SAR Line / Dots" }],
    },
    ichimoku: {
      type: "ichimoku", name: "Ichimoku Cloud", shortName: "Ichimoku", pane: "overlay",
      desc: "Conversion, Base, and Leading Span A/B trend equilibrium cloud.",
      defaultParams: { tenkan: 9, kijun: 26, senkouB: 52 },
      paramDefs: [
        { key: "tenkan", label: "Conversion (Tenkan)", type: "int", min: 2, max: 100, step: 1 },
        { key: "kijun", label: "Base (Kijun)", type: "int", min: 2, max: 200, step: 1 },
        { key: "senkouB", label: "Leading Span B", type: "int", min: 5, max: 300, step: 1 },
      ],
      defaultStyle: { color: "#ff453a", color2: "#0a84ff", color3: "#30d158", color4: "#ff9f0a", lineWidth: 1, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "Conversion (Tenkan)" },
        { key: "color2", label: "Base (Kijun)" },
        { key: "color3", label: "Span A" },
        { key: "color4", label: "Span B" },
      ],
    },
    volume: {
      type: "volume", name: "Volume + MA", shortName: "Vol", pane: "overlay",
      desc: "Real session OHLCV volume bars with optional customizable Volume MA.",
      defaultParams: { maLength: 20, showMA: true },
      paramDefs: [
        { key: "maLength", label: "Volume MA Length", type: "int", min: 2, max: 200, step: 1 },
        { key: "showMA", label: "Show Volume MA Line", type: "bool" },
      ],
      defaultStyle: { color: "#30d158", color2: "#ff453a", color3: "#ffd60a", lineWidth: 1, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "Up Volume Color" },
        { key: "color2", label: "Down Volume Color" },
        { key: "color3", label: "Volume MA Line" },
      ],
    },
    rsi: {
      type: "rsi", name: "Relative Strength Index", shortName: "RSI", pane: "osc",
      desc: "Momentum oscillator with configurable length, signal MA, & OB/OS levels.",
      defaultParams: { length: 14, source: "close", maLength: 14, showMA: false, obLevel: 70, osLevel: 30 },
      paramDefs: [
        { key: "length", label: "RSI Length", type: "int", min: 2, max: 100, step: 1 },
        { key: "source", label: "Source", type: "select", options: ["close", "hl2", "hlc3"] },
        { key: "showMA", label: "Show RSI-Based MA", type: "bool" },
        { key: "maLength", label: "MA Length", type: "int", min: 2, max: 100, step: 1 },
        { key: "obLevel", label: "Overbought Level", type: "int", min: 50, max: 95, step: 1 },
        { key: "osLevel", label: "Oversold Level", type: "int", min: 5, max: 50, step: 1 },
      ],
      defaultStyle: { color: "#bf5af2", color2: "#ffd60a", color3: "#ff453a", color4: "#30d158", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "RSI Line" },
        { key: "color2", label: "RSI MA Line" },
        { key: "color3", label: "Upper Band (OB)" },
        { key: "color4", label: "Lower Band (OS)" },
      ],
    },
    macd: {
      type: "macd", name: "MACD", shortName: "MACD", pane: "osc",
      desc: "Moving Average Convergence Divergence with custom fast/slow/signal.",
      defaultParams: { fast: 12, slow: 26, signal: 9, source: "close" },
      paramDefs: [
        { key: "fast", label: "Fast Length", type: "int", min: 2, max: 100, step: 1 },
        { key: "slow", label: "Slow Length", type: "int", min: 3, max: 200, step: 1 },
        { key: "signal", label: "Signal Smoothing", type: "int", min: 2, max: 100, step: 1 },
        { key: "source", label: "Source", type: "select", options: ["close", "hl2", "hlc3"] },
      ],
      defaultStyle: { color: "#0a84ff", color2: "#ff9f0a", color3: "#30d158", color4: "#ff453a", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "MACD Line" },
        { key: "color2", label: "Signal Line" },
        { key: "color3", label: "Histogram (+)" },
        { key: "color4", label: "Histogram (-)" },
      ],
    },
    stoch: {
      type: "stoch", name: "Stochastic Oscillator", shortName: "Stoch", pane: "osc",
      desc: "Momentum %K and %D lines with custom smoothing and threshold levels.",
      defaultParams: { kLength: 14, kSmooth: 1, dSmooth: 3, obLevel: 80, osLevel: 20 },
      paramDefs: [
        { key: "kLength", label: "%K Length", type: "int", min: 2, max: 100, step: 1 },
        { key: "kSmooth", label: "%K Smoothing", type: "int", min: 1, max: 25, step: 1 },
        { key: "dSmooth", label: "%D Smoothing", type: "int", min: 1, max: 25, step: 1 },
        { key: "obLevel", label: "Overbought", type: "int", min: 55, max: 95, step: 1 },
        { key: "osLevel", label: "Oversold", type: "int", min: 5, max: 45, step: 1 },
      ],
      defaultStyle: { color: "#0a84ff", color2: "#ff9f0a", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "%K Line" },
        { key: "color2", label: "%D Line" },
      ],
    },
    adx: {
      type: "adx", name: "ADX & DMI (DI+ / DI-)", shortName: "ADX", pane: "osc",
      desc: "Directional Movement Index measuring trend strength & direction.",
      defaultParams: { length: 14 },
      paramDefs: [{ key: "length", label: "DI / ADX Length", type: "int", min: 2, max: 100, step: 1 }],
      defaultStyle: { color: "#ffffff", color2: "#30d158", color3: "#ff453a", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "ADX Line" },
        { key: "color2", label: "DI+ (Bull)" },
        { key: "color3", label: "DI- (Bear)" },
      ],
    },
    atr: {
      type: "atr", name: "Average True Range", shortName: "ATR", pane: "osc",
      desc: "Volatility gauge in dollars/points used for stop distance sizing.",
      defaultParams: { length: 14 },
      paramDefs: [{ key: "length", label: "ATR Length", type: "int", min: 2, max: 100, step: 1 }],
      defaultStyle: { color: "#64d2ff", lineWidth: 2, lineStyle: 0 },
      styleDefs: [{ key: "color", label: "ATR Color" }],
    },
    obv: {
      type: "obv", name: "On-Balance Volume", shortName: "OBV", pane: "osc",
      desc: "Cumulative volume pressure line with optional OBV Signal MA.",
      defaultParams: { maLength: 20, showMA: false },
      paramDefs: [
        { key: "showMA", label: "Show OBV Signal MA", type: "bool" },
        { key: "maLength", label: "MA Length", type: "int", min: 2, max: 200, step: 1 },
      ],
      defaultStyle: { color: "#30d158", color2: "#ff9f0a", lineWidth: 2, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "OBV Line" },
        { key: "color2", label: "OBV MA Line" },
      ],
    },
    cci: {
      type: "cci", name: "Commodity Channel Index", shortName: "CCI", pane: "osc",
      desc: "Cyclic momentum deviation index with +100/-100 extreme levels.",
      defaultParams: { length: 20, obLevel: 100, osLevel: -100 },
      paramDefs: [
        { key: "length", label: "CCI Length", type: "int", min: 2, max: 150, step: 1 },
        { key: "obLevel", label: "Upper Band", type: "int", min: 50, max: 300, step: 10 },
        { key: "osLevel", label: "Lower Band", type: "int", min: -300, max: -50, step: 10 },
      ],
      defaultStyle: { color: "#64d2ff", lineWidth: 2, lineStyle: 0 },
      styleDefs: [{ key: "color", label: "CCI Line" }],
    },
    mfi: {
      type: "mfi", name: "Money Flow Index", shortName: "MFI", pane: "osc",
      desc: "Volume-weighted RSI measuring buying vs selling money flow (0–100).",
      defaultParams: { length: 14, obLevel: 80, osLevel: 20 },
      paramDefs: [
        { key: "length", label: "MFI Length", type: "int", min: 2, max: 100, step: 1 },
        { key: "obLevel", label: "Overbought", type: "int", min: 55, max: 95, step: 1 },
        { key: "osLevel", label: "Oversold", type: "int", min: 5, max: 45, step: 1 },
      ],
      defaultStyle: { color: "#34d399", lineWidth: 2, lineStyle: 0 },
      styleDefs: [{ key: "color", label: "MFI Line" }],
    },
    willr: {
      type: "willr", name: "Williams %R", shortName: "Will%R", pane: "osc",
      desc: "Close location relative to recent high-low range (-100 to 0).",
      defaultParams: { length: 14, obLevel: -20, osLevel: -80 },
      paramDefs: [
        { key: "length", label: "Length", type: "int", min: 2, max: 100, step: 1 },
        { key: "obLevel", label: "Upper Level", type: "int", min: -40, max: -5, step: 1 },
        { key: "osLevel", label: "Lower Level", type: "int", min: -95, max: -60, step: 1 },
      ],
      defaultStyle: { color: "#ff9f0a", lineWidth: 2, lineStyle: 0 },
      styleDefs: [{ key: "color", label: "%R Line" }],
    },
    vp: {
      type: "vp", name: "Volume Profile (Visible Range)", shortName: "VolProfile", pane: "overlay",
      desc: "Horizontal volume-by-price histogram on right edge + Point of Control (POC).",
      defaultParams: { bins: 24, showPOC: true },
      paramDefs: [
        { key: "bins", label: "Price Rows (Bins)", type: "int", min: 8, max: 60, step: 2 },
        { key: "showPOC", label: "Show Point of Control (POC)", type: "bool" },
      ],
      defaultStyle: { color: "#0a84ff", color2: "#ffd60a", lineWidth: 1, lineStyle: 0 },
      styleDefs: [
        { key: "color", label: "Profile Bars Color" },
        { key: "color2", label: "POC Line Color" },
      ],
    },
  };

  function getSourceArray(candles, source = "close") {
    return candles.map((c) => {
      if (source === "open") return c.open;
      if (source === "high") return c.high;
      if (source === "low") return c.low;
      if (source === "hl2") return (c.high + c.low) / 2;
      if (source === "hlc3") return (c.high + c.low + c.close) / 3;
      if (source === "ohlc4") return (c.open + c.high + c.low + c.close) / 4;
      return c.close;
    });
  }

  function applyOffset(times, vals, offset = 0) {
    const off = parseInt(offset || 0, 10) || 0;
    const out = [];
    for (let i = 0; i < times.length; i++) {
      const srcIdx = i - off;
      if (srcIdx >= 0 && srcIdx < vals.length && vals[srcIdx] != null && !Number.isNaN(vals[srcIdx])) {
        out.push({ time: times[i], value: Number(vals[srcIdx].toFixed(4)) });
      }
    }
    return out;
  }

  function calcSMA(arr, len) {
    const out = new Array(arr.length).fill(null);
    const L = Math.max(1, parseInt(len, 10) || 1);
    let sum = 0;
    let valid = 0;
    for (let i = 0; i < arr.length; i++) {
      const v = arr[i];
      if (v != null && !Number.isNaN(v)) {
        sum += v;
        valid++;
      }
      if (i >= L) {
        const old = arr[i - L];
        if (old != null && !Number.isNaN(old)) {
          sum -= old;
          valid--;
        }
      }
      if (i >= L - 1 && valid === L) out[i] = sum / L;
    }
    return out;
  }

  function calcEMA(arr, len) {
    const out = new Array(arr.length).fill(null);
    const L = Math.max(1, parseInt(len, 10) || 1);
    const k = 2 / (L + 1);
    let prev = null;
    let seedSum = 0;
    let seedCnt = 0;
    for (let i = 0; i < arr.length; i++) {
      const v = arr[i];
      if (v == null || Number.isNaN(v)) continue;
      if (prev === null) {
        seedSum += v;
        seedCnt++;
        if (seedCnt === L) {
          prev = seedSum / L;
          out[i] = prev;
        }
      } else {
        prev = v * k + prev * (1 - k);
        out[i] = prev;
      }
    }
    return out;
  }

  function calcWMA(arr, len) {
    const out = new Array(arr.length).fill(null);
    const L = Math.max(1, parseInt(len, 10) || 1);
    const denom = (L * (L + 1)) / 2;
    for (let i = L - 1; i < arr.length; i++) {
      let num = 0;
      let ok = true;
      for (let j = 0; j < L; j++) {
        const v = arr[i - L + 1 + j];
        if (v == null || Number.isNaN(v)) { ok = false; break; }
        num += v * (j + 1);
      }
      if (ok) out[i] = num / denom;
    }
    return out;
  }

  function calcRMA(arr, len) {
    const out = new Array(arr.length).fill(null);
    const L = Math.max(1, parseInt(len, 10) || 1);
    const alpha = 1 / L;
    let prev = null;
    let sum = 0;
    let cnt = 0;
    for (let i = 0; i < arr.length; i++) {
      const v = arr[i];
      if (v == null || Number.isNaN(v)) continue;
      if (prev === null) {
        sum += v;
        cnt++;
        if (cnt === L) {
          prev = sum / L;
          out[i] = prev;
        }
      } else {
        prev = alpha * v + (1 - alpha) * prev;
        out[i] = prev;
      }
    }
    return out;
  }

  function calcTR(candles) {
    return candles.map((c, i) => {
      if (i === 0) return c.high - c.low;
      const pc = candles[i - 1].close;
      return Math.max(c.high - c.low, Math.abs(c.high - pc), Math.abs(c.low - pc));
    });
  }

  function computeHeikinAshi(candles) {
    const out = [];
    let prevOpen = null;
    let prevClose = null;
    for (let i = 0; i < candles.length; i++) {
      const c = candles[i];
      const haClose = (c.open + c.high + c.low + c.close) / 4;
      const haOpen = prevOpen === null ? (c.open + c.close) / 2 : (prevOpen + prevClose) / 2;
      const haHigh = Math.max(c.high, haOpen, haClose);
      const haLow = Math.min(c.low, haOpen, haClose);
      out.push({
        time: c.time,
        open: Number(haOpen.toFixed(2)),
        high: Number(haHigh.toFixed(2)),
        low: Number(haLow.toFixed(2)),
        close: Number(haClose.toFixed(2)),
      });
      prevOpen = haOpen;
      prevClose = haClose;
    }
    return out;
  }

  function computeSeries(type, rawParams, candles, volumeBars = []) {
    const def = CATALOG[type];
    if (!def || !candles?.length) return {};
    const p = { ...def.defaultParams, ...(rawParams || {}) };
    const times = candles.map((c) => c.time);
    const volArr = volumeBars.length === candles.length ? volumeBars.map((v) => v.value || 0) : new Array(candles.length).fill(0);

    if (type === "ema") {
      const vals = calcEMA(getSourceArray(candles, p.source), p.length);
      return { main: applyOffset(times, vals, p.offset) };
    }
    if (type === "sma") {
      const vals = calcSMA(getSourceArray(candles, p.source), p.length);
      return { main: applyOffset(times, vals, p.offset) };
    }
    if (type === "wma") {
      const vals = calcWMA(getSourceArray(candles, p.source), p.length);
      return { main: applyOffset(times, vals, p.offset) };
    }
    if (type === "bb") {
      const src = getSourceArray(candles, p.source);
      const L = Math.max(2, parseInt(p.length, 10) || 20);
      const mult = Number(p.mult || 2.0);
      const mid = calcSMA(src, L);
      const up = new Array(src.length).fill(null);
      const dn = new Array(src.length).fill(null);
      for (let i = L - 1; i < src.length; i++) {
        if (mid[i] == null) continue;
        let sq = 0;
        for (let j = i - L + 1; j <= i; j++) sq += Math.pow(src[j] - mid[i], 2);
        const sd = Math.sqrt(sq / L);
        up[i] = mid[i] + mult * sd;
        dn[i] = mid[i] - mult * sd;
      }
      return {
        upper: applyOffset(times, up, 0),
        middle: applyOffset(times, mid, 0),
        lower: applyOffset(times, dn, 0),
      };
    }
    if (type === "donchian") {
      const L = Math.max(2, parseInt(p.length, 10) || 20);
      const up = new Array(candles.length).fill(null);
      const dn = new Array(candles.length).fill(null);
      const mid = new Array(candles.length).fill(null);
      for (let i = L - 1; i < candles.length; i++) {
        let hi = -Infinity, lo = Infinity;
        for (let j = i - L + 1; j <= i; j++) {
          if (candles[j].high > hi) hi = candles[j].high;
          if (candles[j].low < lo) lo = candles[j].low;
        }
        up[i] = hi;
        dn[i] = lo;
        mid[i] = (hi + lo) / 2;
      }
      return {
        upper: applyOffset(times, up, 0),
        middle: applyOffset(times, mid, 0),
        lower: applyOffset(times, dn, 0),
      };
    }
    if (type === "vwap") {
      const vwap = new Array(candles.length).fill(null);
      const up = new Array(candles.length).fill(null);
      const dn = new Array(candles.length).fill(null);
      const mult = Number(p.bandMult || 1.5);
      let cumPV = 0, cumV = 0, cumPV2 = 0, prevDay = null;
      const isIntraday = typeof times[0] === "number";
      for (let i = 0; i < candles.length; i++) {
        if (isIntraday) {
          const day = new Date(times[i] * 1000).toISOString().slice(0, 10);
          if (day !== prevDay) {
            cumPV = 0; cumV = 0; cumPV2 = 0;
            prevDay = day;
          }
        }
        const tp = (candles[i].high + candles[i].low + candles[i].close) / 3;
        const v = volArr[i] || 1;
        cumPV += tp * v;
        cumPV2 += tp * tp * v;
        cumV += v;
        const val = cumV > 0 ? cumPV / cumV : tp;
        vwap[i] = val;
        const variance = Math.max(0, cumPV2 / Math.max(1, cumV) - val * val);
        const sd = Math.sqrt(variance);
        up[i] = val + mult * sd;
        dn[i] = val - mult * sd;
      }
      return {
        main: applyOffset(times, vwap, 0),
        upper: p.showBands ? applyOffset(times, up, 0) : [],
        lower: p.showBands ? applyOffset(times, dn, 0) : [],
      };
    }
    if (type === "supertrend") {
      const L = Math.max(1, parseInt(p.atrPeriod, 10) || 10);
      const mult = Number(p.mult || 3.0);
      const atr = calcRMA(calcTR(candles), L);
      const n = candles.length;
      const upper = new Array(n).fill(null);
      const lower = new Array(n).fill(null);
      const bullPoints = [];
      const bearPoints = [];
      let bull = true;
      for (let i = 0; i < n; i++) {
        const hl2 = (candles[i].high + candles[i].low) / 2;
        if (atr[i] == null) {
          bullPoints.push({ time: times[i] });
          bearPoints.push({ time: times[i] });
          continue;
        }
        const ub = hl2 + mult * atr[i];
        const lb = hl2 - mult * atr[i];
        upper[i] = i > 0 && upper[i - 1] != null && (ub < upper[i - 1] || candles[i - 1].close > upper[i - 1]) ? ub : (i > 0 && upper[i - 1] != null ? upper[i - 1] : ub);
        lower[i] = i > 0 && lower[i - 1] != null && (lb > lower[i - 1] || candles[i - 1].close < lower[i - 1]) ? lb : (i > 0 && lower[i - 1] != null ? lower[i - 1] : lb);
        if (bull && candles[i].close < lower[i]) bull = false;
        else if (!bull && candles[i].close > upper[i]) bull = true;

        if (bull) {
          bullPoints.push({ time: times[i], value: Number(lower[i].toFixed(2)) });
          bearPoints.push({ time: times[i] });
        } else {
          bearPoints.push({ time: times[i], value: Number(upper[i].toFixed(2)) });
          bullPoints.push({ time: times[i] });
        }
      }
      return { bull: bullPoints, bear: bearPoints };
    }
    if (type === "psar") {
      const step = Number(p.step || 0.02);
      const maxStep = Number(p.maxStep || 0.2);
      const n = candles.length;
      const sar = new Array(n).fill(null);
      let bull = true, af = step, ep = candles[0].high;
      sar[0] = candles[0].low;
      for (let i = 1; i < n; i++) {
        let s = sar[i - 1] + af * (ep - sar[i - 1]);
        if (bull) {
          if (i >= 2) s = Math.min(s, candles[i - 1].low, candles[i - 2].low);
          if (candles[i].low < s) {
            bull = false; s = ep; ep = candles[i].low; af = step;
          } else if (candles[i].high > ep) {
            ep = candles[i].high; af = Math.min(maxStep, af + step);
          }
        } else {
          if (i >= 2) s = Math.max(s, candles[i - 1].high, candles[i - 2].high);
          if (candles[i].high > s) {
            bull = true; s = ep; ep = candles[i].high; af = step;
          } else if (candles[i].low < ep) {
            ep = candles[i].low; af = Math.min(maxStep, af + step);
          }
        }
        sar[i] = s;
      }
      return { main: applyOffset(times, sar, 0) };
    }
    if (type === "ichimoku") {
      const midHL = (len) => {
        const L = Math.max(2, parseInt(len, 10));
        return candles.map((_, i) => {
          if (i < L - 1) return null;
          let hi = -Infinity, lo = Infinity;
          for (let j = i - L + 1; j <= i; j++) {
            if (candles[j].high > hi) hi = candles[j].high;
            if (candles[j].low < lo) lo = candles[j].low;
          }
          return (hi + lo) / 2;
        });
      };
      const tenkan = midHL(p.tenkan);
      const kijun = midHL(p.kijun);
      const spanA = tenkan.map((t, i) => (t != null && kijun[i] != null ? (t + kijun[i]) / 2 : null));
      const spanB = midHL(p.senkouB);
      return {
        tenkan: applyOffset(times, tenkan, 0),
        kijun: applyOffset(times, kijun, 0),
        spanA: applyOffset(times, spanA, p.kijun),
        spanB: applyOffset(times, spanB, p.kijun),
      };
    }
    if (type === "volume") {
      const ma = calcSMA(volArr, p.maLength);
      return {
        bars: candles.map((c, i) => ({
          time: c.time,
          value: volArr[i],
          isUp: c.close >= c.open,
        })),
        ma: p.showMA ? applyOffset(times, ma, 0) : [],
      };
    }
    if (type === "rsi") {
      const src = getSourceArray(candles, p.source);
      const L = Math.max(2, parseInt(p.length, 10) || 14);
      const gains = new Array(src.length).fill(0);
      const losses = new Array(src.length).fill(0);
      for (let i = 1; i < src.length; i++) {
        const d = src[i] - src[i - 1];
        gains[i] = d > 0 ? d : 0;
        losses[i] = d < 0 ? -d : 0;
      }
      const avgG = calcRMA(gains.slice(1), L);
      const avgL = calcRMA(losses.slice(1), L);
      const rsi = [null, ...avgG.map((g, idx) => {
        const l = avgL[idx];
        if (g == null || l == null) return null;
        if (l === 0) return 100;
        return 100 - 100 / (1 + g / l);
      })];
      const rsiMa = p.showMA ? calcSMA(rsi, p.maLength) : [];
      return {
        main: applyOffset(times, rsi, 0),
        ma: p.showMA ? applyOffset(times, rsiMa, 0) : [],
      };
    }
    if (type === "macd") {
      const src = getSourceArray(candles, p.source);
      const fast = calcEMA(src, p.fast);
      const slow = calcEMA(src, p.slow);
      const macdLine = src.map((_, i) => (fast[i] != null && slow[i] != null ? fast[i] - slow[i] : null));
      // Compute signal EMA only starting from first non-null MACD value
      const firstValid = macdLine.findIndex((v) => v != null);
      const sigFull = new Array(src.length).fill(null);
      if (firstValid >= 0) {
        const subSig = calcEMA(macdLine.slice(firstValid), p.signal);
        for (let i = 0; i < subSig.length; i++) sigFull[firstValid + i] = subSig[i];
      }
      const hist = macdLine.map((m, i) => (m != null && sigFull[i] != null ? m - sigFull[i] : null));
      return {
        macd: applyOffset(times, macdLine, 0),
        signal: applyOffset(times, sigFull, 0),
        hist: times.map((t, i) => (hist[i] != null ? { time: t, value: Number(hist[i].toFixed(4)), pos: hist[i] >= 0 } : null)).filter(Boolean),
      };
    }
    if (type === "stoch") {
      const L = Math.max(2, parseInt(p.kLength, 10) || 14);
      const rawK = candles.map((_, i) => {
        if (i < L - 1) return null;
        let hi = -Infinity, lo = Infinity;
        for (let j = i - L + 1; j <= i; j++) {
          if (candles[j].high > hi) hi = candles[j].high;
          if (candles[j].low < lo) lo = candles[j].low;
        }
        return hi === lo ? 50 : ((candles[i].close - lo) / (hi - lo)) * 100;
      });
      const kSmoothed = parseInt(p.kSmooth, 10) > 1 ? calcSMA(rawK, p.kSmooth) : rawK;
      const dLine = calcSMA(kSmoothed, p.dSmooth);
      return {
        k: applyOffset(times, kSmoothed, 0),
        d: applyOffset(times, dLine, 0),
      };
    }
    if (type === "adx") {
      const L = Math.max(2, parseInt(p.length, 10) || 14);
      const tr = calcTR(candles);
      const pdm = candles.map((c, i) => {
        if (i === 0) return 0;
        const up = c.high - candles[i - 1].high;
        const dn = candles[i - 1].low - c.low;
        return up > dn && up > 0 ? up : 0;
      });
      const mdm = candles.map((c, i) => {
        if (i === 0) return 0;
        const up = c.high - candles[i - 1].high;
        const dn = candles[i - 1].low - c.low;
        return dn > up && dn > 0 ? dn : 0;
      });
      const atrR = calcRMA(tr, L);
      const pR = calcRMA(pdm, L);
      const mR = calcRMA(mdm, L);
      const diP = atrR.map((a, i) => (a > 0 && pR[i] != null ? (100 * pR[i]) / a : null));
      const diM = atrR.map((a, i) => (a > 0 && mR[i] != null ? (100 * mR[i]) / a : null));
      const dx = diP.map((dp, i) => (dp != null && diM[i] != null && dp + diM[i] > 0 ? (100 * Math.abs(dp - diM[i])) / (dp + diM[i]) : null));
      const adx = calcRMA(dx, L);
      return {
        adx: applyOffset(times, adx, 0),
        diPlus: applyOffset(times, diP, 0),
        diMinus: applyOffset(times, diM, 0),
      };
    }
    if (type === "atr") {
      const atr = calcRMA(calcTR(candles), p.length);
      return { main: applyOffset(times, atr, 0) };
    }
    if (type === "obv") {
      const obv = new Array(candles.length).fill(0);
      for (let i = 1; i < candles.length; i++) {
        if (candles[i].close > candles[i - 1].close) obv[i] = obv[i - 1] + volArr[i];
        else if (candles[i].close < candles[i - 1].close) obv[i] = obv[i - 1] - volArr[i];
        else obv[i] = obv[i - 1];
      }
      const ma = p.showMA ? calcSMA(obv, p.maLength) : [];
      return {
        main: applyOffset(times, obv, 0),
        ma: p.showMA ? applyOffset(times, ma, 0) : [],
      };
    }
    if (type === "cci") {
      const L = Math.max(2, parseInt(p.length, 10) || 20);
      const tp = candles.map((c) => (c.high + c.low + c.close) / 3);
      const sma = calcSMA(tp, L);
      const cci = new Array(tp.length).fill(null);
      for (let i = L - 1; i < tp.length; i++) {
        if (sma[i] == null) continue;
        let md = 0;
        for (let j = i - L + 1; j <= i; j++) md += Math.abs(tp[j] - sma[i]);
        md /= L;
        cci[i] = md === 0 ? 0 : (tp[i] - sma[i]) / (0.015 * md);
      }
      return { main: applyOffset(times, cci, 0) };
    }
    if (type === "mfi") {
      const L = Math.max(2, parseInt(p.length, 10) || 14);
      const tp = candles.map((c) => (c.high + c.low + c.close) / 3);
      const posF = new Array(candles.length).fill(0);
      const negF = new Array(candles.length).fill(0);
      for (let i = 1; i < candles.length; i++) {
        const mf = tp[i] * volArr[i];
        if (tp[i] > tp[i - 1]) posF[i] = mf;
        else if (tp[i] < tp[i - 1]) negF[i] = mf;
      }
      const mfi = new Array(candles.length).fill(null);
      for (let i = L; i < candles.length; i++) {
        let pSum = 0, nSum = 0;
        for (let j = i - L + 1; j <= i; j++) {
          pSum += posF[j];
          nSum += negF[j];
        }
        mfi[i] = nSum === 0 ? 100 : 100 - 100 / (1 + pSum / nSum);
      }
      return { main: applyOffset(times, mfi, 0) };
    }
    if (type === "willr") {
      const L = Math.max(2, parseInt(p.length, 10) || 14);
      const wr = candles.map((_, i) => {
        if (i < L - 1) return null;
        let hi = -Infinity, lo = Infinity;
        for (let j = i - L + 1; j <= i; j++) {
          if (candles[j].high > hi) hi = candles[j].high;
          if (candles[j].low < lo) lo = candles[j].low;
        }
        return hi === lo ? -50 : ((hi - candles[i].close) / (hi - lo)) * -100;
      });
      return { main: applyOffset(times, wr, 0) };
    }
    if (type === "vp") {
      const bins = Math.max(8, Math.min(60, parseInt(p.bins, 10) || 24));
      let lo = Infinity, hi = -Infinity;
      candles.forEach((c) => {
        if (c.low < lo) lo = c.low;
        if (c.high > hi) hi = c.high;
      });
      const span = Math.max(0.01, hi - lo);
      const step = span / bins;
      const buckets = new Array(bins).fill(0);
      candles.forEach((c, idx) => {
        const tp = (c.high + c.low + c.close) / 3;
        const bIdx = Math.max(0, Math.min(bins - 1, Math.floor((tp - lo) / step)));
        buckets[bIdx] += volArr[idx] || 1;
      });
      const maxVol = Math.max(1, ...buckets);
      let pocIdx = 0;
      for (let i = 1; i < bins; i++) {
        if (buckets[i] > buckets[pocIdx]) pocIdx = i;
      }
      const pocPrice = lo + (pocIdx + 0.5) * step;
      return {
        bins,
        lo,
        step,
        pocPrice,
        buckets: buckets.map((v, idx) => ({
          low: lo + idx * step,
          high: lo + (idx + 1) * step,
          ratio: v / maxVol,
          vol: v,
          isPoc: idx === pocIdx,
        })),
      };
    }
    return {};
  }

  function formatTitle(ind) {
    const def = CATALOG[ind.type];
    if (!def) return ind.type.toUpperCase();
    const p = { ...def.defaultParams, ...(ind.params || {}) };
    if (["ema", "sma", "wma", "donchian", "adx", "atr", "cci", "mfi", "willr"].includes(ind.type)) {
      return `${def.shortName} (${p.length})`;
    }
    if (ind.type === "vp") return `Vol Profile (${p.bins}b)`;
    if (ind.type === "rsi") return `RSI (${p.length}${p.showMA ? `, MA ${p.maLength}` : ""})`;
    if (ind.type === "bb") return `BB (${p.length}, ${p.mult})`;
    if (ind.type === "supertrend") return `SuperTrend (${p.atrPeriod}, ${p.mult})`;
    if (ind.type === "macd") return `MACD (${p.fast}, ${p.slow}, ${p.signal})`;
    if (ind.type === "stoch") return `Stoch (${p.kLength}, ${p.kSmooth}, ${p.dSmooth})`;
    if (ind.type === "psar") return `SAR (${p.step}, ${p.maxStep})`;
    if (ind.type === "ichimoku") return `Ichimoku (${p.tenkan}, ${p.kijun}, ${p.senkouB})`;
    if (ind.type === "volume") return `Volume${p.showMA ? ` (MA ${p.maLength})` : ""}`;
    if (ind.type === "vwap") return `VWAP${p.showBands ? ` (±${p.bandMult})` : ""}`;
    if (ind.type === "obv") return `OBV${p.showMA ? ` (MA ${p.maLength})` : ""}`;
    return def.shortName;
  }

  window.TVIndicators = {
    SWATCHES,
    CATALOG,
    computeHeikinAshi,
    computeSeries,
    formatTitle,
  };
})();
