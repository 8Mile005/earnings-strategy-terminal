/* Chart Terminal PRO — Complete TradingView Workstation (Zero Subscription Fees) */

(function () {
  const LS_IND_KEY = "ee_tvp_indicators_v2";
  const LS_CFG_KEY = "ee_tvp_chart_settings_v2";
  const LS_DRAW_PREFIX = "ee_tvp_drawings_v2_";
  const LS_ALERTS_KEY = "ee_tvp_alerts_v1";

  const DEFAULT_CHART_SETTINGS = {
    upColor: "#30d158",
    downColor: "#ff453a",
    wickUpColor: "#30d158",
    wickDownColor: "#ff453a",
    borderVisible: false,
    bgColor: "#0a0f1a",
    showGrid: true,
    gridColor: "#1e293b",
    textColor: "#94a3b8",
    crosshairMode: 0, // 0=Normal, 1=Magnet
    scaleMode: 0,     // 0=Normal, 1=Log, 2=Percentage
    autoScale: true,
    showLastPriceLine: true,
  };

  function makeDefaultIndicators() {
    return [
      { uid: "ind_ema20", type: "ema", visible: true, params: { length: 20, source: "close", offset: 0 }, style: { color: "#ff9f0a", lineWidth: 2, lineStyle: 0 } },
      { uid: "ind_ema200", type: "ema", visible: true, params: { length: 200, source: "close", offset: 0 }, style: { color: "#ffffff", lineWidth: 2, lineStyle: 0 } },
      { uid: "ind_vol", type: "volume", visible: true, params: { maLength: 20, showMA: true }, style: { color: "#30d158", color2: "#ff453a", color3: "#ffd60a", lineWidth: 1, lineStyle: 0 } },
      { uid: "ind_rsi14", type: "rsi", visible: true, params: { length: 14, source: "close", maLength: 14, showMA: false, obLevel: 70, osLevel: 30 }, style: { color: "#bf5af2", color2: "#ffd60a", color3: "#ff453a", color4: "#30d158", lineWidth: 2, lineStyle: 0 } },
    ];
  }

  function loadStoredJson(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      return raw ? JSON.parse(raw) : fallback;
    } catch (_) {
      return fallback;
    }
  }

  function saveStoredJson(key, val) {
    try { localStorage.setItem(key, JSON.stringify(val)); } catch (_) {}
  }

  const tvState = {
    initialized: false,
    symbol: "AAPL",
    timeframe: "1d",
    style: "candles",
    showEarnings: true,
    showTrades: false,
    showPlanLines: false,
    showDrawings: true,
    side: "LONG",
    dockTab: "trade",
    tool: "cursor",
    pendingPt: null,
    selectedDrawIdx: -1,
    drawings: [],
    redoStack: [],
    alerts: loadStoredJson(LS_ALERTS_KEY, null) || [],
    alertLines: [],
    journalTradesCache: [],
    replay: { active: false, pickMode: false, idx: -1, playing: false, timer: null, speed: 450 },
    layoutMode: "1x1",
    splitCharts: [],
    splitConfigs: [
      { symbol: "SPY", timeframe: "1d" },
      { symbol: "AAPL", timeframe: "15m" },
      { symbol: "AAPL", timeframe: "1h" },
    ],
    drawStyle: { color: "#3b9eff", lineWidth: 2, lineStyle: "solid", magnet: false },
    activeIndicators: loadStoredJson(LS_IND_KEY, null) || makeDefaultIndicators(),
    chartSettings: { ...DEFAULT_CHART_SETTINGS, ...(loadStoredJson(LS_CFG_KEY, {}) || {}) },
    compareList: [], // { symbol, color, data }
    data: null,
    mainChart: null,
    priceSeries: null,
    compareSeriesMap: {},
    indReadouts: {}, // uid -> { seriesList: [s], formatFn: (param)=>str }
    planLines: [],
    oscCharts: [],
    syncingRange: false,
    editingIndUid: null,
    editingIndDraft: null,
    editingIndTab: "inputs",
    chartModalTab: "symbol",
    pendingTextPt: null,
  };

  const TAB_TITLES = {
    dashboard: "Dashboard · Market Command",
    tvchart: "Chart Terminal PRO",
    scanner: "Today & 1D Scanner",
    calendar: "5–7 Day Earnings Calendar",
    history: "History Database",
    acf: "ACF 10-K Intrinsic Valuation",
    "acf-basket": "Long Basket Screener",
    bullish: "Bullish Ideas Lab (67)",
    analytics: "Performance Lab",
    recommendations: "Trade Rec Agent (3:1)",
    test5k: "Test 18K Monthly Challenge ($3K × 6)",
    journal: "Joint Trading Journal (3 Diagrams)",
    research: "2-Yr Research & Pre-Earnings Fin",
    agent: "Autonomous Main Agent",
  };

  window.updateMacosWindowTitle = function (tab) {
    const el = document.getElementById("macosWindowTitle");
    if (el) el.textContent = TAB_TITLES[tab] || "EarningsEdge · macOS Pro";
  };

  window.openInTvTerminal = function (sym) {
    if (!sym) return;
    tvState.symbol = String(sym).trim().toUpperCase();
    const inp = document.getElementById("tvpSymInput");
    if (inp) inp.value = tvState.symbol;
    if (typeof switchTab === "function") switchTab("tvchart");
  };

  function persistIndicators() {
    saveStoredJson(LS_IND_KEY, tvState.activeIndicators);
    updateIndicatorCountBadge();
  }

  function persistChartSettings() {
    saveStoredJson(LS_CFG_KEY, tvState.chartSettings);
  }

  function loadSymbolDrawings(sym) {
    return loadStoredJson(LS_DRAW_PREFIX + String(sym || "AAPL").toUpperCase(), []) || [];
  }

  function persistDrawings() {
    saveStoredJson(LS_DRAW_PREFIX + tvState.symbol, tvState.drawings);
  }

  function updateIndicatorCountBadge() {
    const b = document.getElementById("tvpIndBadge");
    if (b) b.textContent = String(tvState.activeIndicators.filter((i) => i.visible !== false).length);
  }

  // =========================================================================
  // ORDER PLAN LINES & TRADE TICKET PREVIEW
  // =========================================================================
  function clearPlanLines() {
    if (!tvState.priceSeries) return;
    tvState.planLines.forEach((pl) => {
      try { tvState.priceSeries.removePriceLine(pl); } catch (_) {}
    });
    tvState.planLines = [];
  }

  function drawPlanLinesOnChart() {
    clearPlanLines();
    if (!tvState.priceSeries) return;
    const e = parseFloat(document.getElementById("tvpOrdEntry")?.value);
    const sl = parseFloat(document.getElementById("tvpOrdSl")?.value);
    const tp = parseFloat(document.getElementById("tvpOrdTp")?.value);
    const addLine = (px, color, title) => {
      if (!(px > 0)) return;
      tvState.planLines.push(
        tvState.priceSeries.createPriceLine({
          price: px,
          color,
          lineWidth: 1.5,
          lineStyle: window.LightweightCharts.LineStyle.Dashed,
          axisLabelVisible: true,
          title,
        })
      );
    };
    addLine(e, "#60a5fa", "ENTRY");
    addLine(sl, "#ff453a", "SL (-1R)");
    addLine(tp, "#30d158", "TP (+3R)");
  }

  function updateOrderPreview() {
    const e = parseFloat(document.getElementById("tvpOrdEntry")?.value) || 0;
    const sl = parseFloat(document.getElementById("tvpOrdSl")?.value) || 0;
    const tp = parseFloat(document.getElementById("tvpOrdTp")?.value) || 0;
    const sh = parseFloat(document.getElementById("tvpOrdShares")?.value) || 0;
    const box = document.getElementById("tvpOrdPreview");
    if (!box) return;
    const riskPs = tvState.side === "SHORT" ? sl - e : e - sl;
    const rewardPs = tvState.side === "SHORT" ? e - tp : tp - e;
    const rr = riskPs > 0 && rewardPs > 0 ? (rewardPs / riskPs).toFixed(2) : "—";
    box.innerHTML = `Capital: <strong>$${(e * sh).toFixed(2)}</strong> · Risk (-1R): <strong class="text-rose">-$${Math.max(0, riskPs * sh).toFixed(2)}</strong><br>Target Profit: <strong class="text-emerald">+$${Math.max(0, rewardPs * sh).toFixed(2)}</strong> · Ratio: <strong>${rr}:1</strong>`;
  }

  // =========================================================================
  // INTERACTIVE CANVAS DRAWING ENGINE (Magnet, Custom Colors, Width, Dashed, Select)
  // =========================================================================
  function snapToOHLC(logical, rawPrice) {
    const candles = tvState.data?.candles;
    if (!tvState.drawStyle.magnet || !candles?.length) return rawPrice;
    const idx = Math.max(0, Math.min(candles.length - 1, Math.round(logical)));
    const c = candles[idx];
    if (!c) return rawPrice;
    const candidates = [c.open, c.high, c.low, c.close];
    let best = rawPrice;
    let bestDist = Infinity;
    candidates.forEach((p) => {
      const dist = Math.abs(p - rawPrice);
      if (dist < bestDist) {
        bestDist = dist;
        best = p;
      }
    });
    return best;
  }

  function getCanvasMetrics(clientX, clientY) {
    const canvas = document.getElementById("tvpDrawCanvas");
    if (!canvas || !tvState.mainChart || !tvState.priceSeries) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    const logical = tvState.mainChart.timeScale().coordinateToLogical(x);
    let price = tvState.priceSeries.coordinateToPrice(y);
    if (logical === null || price === null) return null;
    price = snapToOHLC(logical, price);
    return { logical, price, x, y };
  }

  function toPixel(pt) {
    if (!pt || !tvState.mainChart || !tvState.priceSeries) return null;
    const x = tvState.mainChart.timeScale().logicalToCoordinate(pt.logical);
    const y = tvState.priceSeries.priceToCoordinate(pt.price);
    if (x === null || y === null) return null;
    return { x, y };
  }

  function applyDashStyle(ctx, lineStyle) {
    if (lineStyle === "dashed") ctx.setLineDash([7, 5]);
    else if (lineStyle === "dotted") ctx.setLineDash([2, 4]);
    else ctx.setLineDash([]);
  }

  function hexToRgba(hex, alpha = 0.16) {
    const h = String(hex || "#3b9eff").replace("#", "");
    if (h.length !== 6) return `rgba(59,158,255,${alpha})`;
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function redrawCanvas() {
    const canvas = document.getElementById("tvpDrawCanvas");
    const wrap = document.getElementById("tvpMainWrap");
    if (!canvas || !wrap) return;
    const dpr = window.devicePixelRatio || 1;
    const w = wrap.clientWidth;
    const h = wrap.clientHeight;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    if (!tvState.showDrawings || !tvState.mainChart || !tvState.priceSeries) return;

    // Volume Profile Horizontal Institutional Histogram + POC on right edge
    const vpInd = tvState.activeIndicators.find((i) => i.type === "vp" && i.visible !== false);
    if (vpInd && window.TVIndicators && tvState.data?.candles?.length) {
      const candlesSrc = tvState.replay.active && tvState.replay.idx >= 0
        ? tvState.data.candles.slice(0, tvState.replay.idx + 1)
        : tvState.data.candles;
      const volSrc = tvState.replay.active && tvState.replay.idx >= 0
        ? tvState.data.volume.slice(0, tvState.replay.idx + 1)
        : tvState.data.volume;
      const vr = tvState.mainChart.timeScale().getVisibleLogicalRange();
      const sI = vr ? Math.max(0, Math.floor(vr.from)) : 0;
      const eI = vr ? Math.min(candlesSrc.length, Math.ceil(vr.to) + 1) : candlesSrc.length;
      const subCandles = candlesSrc.slice(sI, eI);
      const subVol = volSrc.slice(sI, eI);
      const vpRes = window.TVIndicators.computeSeries("vp", vpInd.params, subCandles.length >= 3 ? subCandles : candlesSrc, subVol.length >= 3 ? subVol : volSrc);
      if (vpRes?.buckets?.length) {
        const rightEdge = Math.max(120, w - 64);
        const maxBarW = Math.min(130, w * 0.16);
        const barColor = vpInd.style?.color || "#0a84ff";
        const pocColor = vpInd.style?.color2 || "#ffd60a";
        ctx.save();
        vpRes.buckets.forEach((b) => {
          const yTop = tvState.priceSeries.priceToCoordinate(b.high);
          const yBot = tvState.priceSeries.priceToCoordinate(b.low);
          if (yTop === null || yBot === null) return;
          const bh = Math.max(2, Math.abs(yBot - yTop) - 1);
          const bw = Math.max(2, b.ratio * maxBarW);
          ctx.fillStyle = b.isPoc ? hexToRgba(pocColor, 0.48) : hexToRgba(barColor, 0.28);
          ctx.fillRect(rightEdge - bw, Math.min(yTop, yBot), bw, bh);
        });
        if (vpInd.params?.showPOC !== false && vpRes.pocPrice) {
          const yPoc = tvState.priceSeries.priceToCoordinate(vpRes.pocPrice);
          if (yPoc !== null) {
            ctx.strokeStyle = pocColor;
            ctx.lineWidth = 1.4;
            ctx.setLineDash([5, 4]);
            ctx.beginPath();
            ctx.moveTo(0, yPoc);
            ctx.lineTo(rightEdge, yPoc);
            ctx.stroke();
            ctx.setLineDash([]);
            ctx.fillStyle = pocColor;
            ctx.font = "700 10px SF Mono, monospace";
            ctx.fillText(`POC $${vpRes.pocPrice.toFixed(2)}`, rightEdge - 95, yPoc - 4);
          }
        }
        ctx.restore();
      }
    }

    tvState.drawings.forEach((d, idx) => {
      const col = d.color || "#3b9eff";
      const lw = Number(d.lineWidth || 2);
      const isSel = idx === tvState.selectedDrawIdx;

      if (d.type === "hline") {
        const y = tvState.priceSeries.priceToCoordinate(d.price);
        if (y === null) return;
        ctx.save();
        ctx.strokeStyle = col;
        ctx.lineWidth = isSel ? lw + 1.5 : lw;
        applyDashStyle(ctx, d.lineStyle || "dashed");
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w - 58, y);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = col;
        ctx.font = "600 10.5px SF Mono, monospace";
        ctx.fillText(`S/R $${Number(d.price).toFixed(2)}`, 10, y - 5);
        ctx.restore();
      } else if (d.type === "vline") {
        const x = tvState.mainChart.timeScale().logicalToCoordinate(d.logical);
        if (x === null) return;
        ctx.save();
        ctx.strokeStyle = col;
        ctx.lineWidth = isSel ? lw + 1.5 : lw;
        applyDashStyle(ctx, d.lineStyle || "dashed");
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, h - 24);
        ctx.stroke();
        ctx.restore();
      } else if (d.type === "trendline" || d.type === "ray") {
        const a = toPixel(d.p1);
        const b = toPixel(d.p2);
        if (!a || !b) return;
        ctx.save();
        ctx.strokeStyle = col;
        ctx.lineWidth = isSel ? lw + 1.5 : lw;
        applyDashStyle(ctx, d.lineStyle || "solid");
        let endX = b.x, endY = b.y;
        if (d.type === "ray" && Math.abs(b.x - a.x) > 0.5) {
          const slope = (b.y - a.y) / (b.x - a.x);
          endX = b.x >= a.x ? w - 50 : 0;
          endY = a.y + slope * (endX - a.x);
        }
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(endX, endY);
        ctx.stroke();
        ctx.setLineDash([]);
        [a, b].forEach((p) => {
          ctx.fillStyle = isSel ? "#fff" : col;
          ctx.beginPath();
          ctx.arc(p.x, p.y, isSel ? 5 : 3.5, 0, Math.PI * 2);
          ctx.fill();
        });
        ctx.restore();
      } else if (d.type === "rect") {
        const a = toPixel(d.p1);
        const b = toPixel(d.p2);
        if (!a || !b) return;
        ctx.save();
        ctx.fillStyle = hexToRgba(col, 0.16);
        ctx.strokeStyle = col;
        ctx.lineWidth = isSel ? lw + 1.2 : lw;
        applyDashStyle(ctx, d.lineStyle || "solid");
        const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
        const rw = Math.abs(b.x - a.x), rh = Math.abs(b.y - a.y);
        ctx.fillRect(x, y, rw, rh);
        ctx.strokeRect(x, y, rw, rh);
        ctx.restore();
      } else if (d.type === "fib") {
        const a = toPixel(d.p1);
        const b = toPixel(d.p2);
        if (!a || !b) return;
        const left = Math.min(a.x, b.x);
        const right = Math.max(a.x, b.x, left + 140);
        const pHigh = Math.max(d.p1.price, d.p2.price);
        const pLow = Math.min(d.p1.price, d.p2.price);
        const span = pHigh - pLow;
        const levels = [
          [0, "#94a3b8"], [0.236, "#64d2ff"], [0.382, "#30d158"],
          [0.5, "#ff9f0a"], [0.618, "#bf5af2"], [0.786, "#ff453a"], [1, "#94a3b8"],
        ];
        ctx.save();
        levels.forEach(([ratio, lvlCol]) => {
          const lvlPx = d.p2.price >= d.p1.price ? pHigh - span * ratio : pLow + span * ratio;
          const y = tvState.priceSeries.priceToCoordinate(lvlPx);
          if (y === null) return;
          ctx.strokeStyle = lvlCol;
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(left, y);
          ctx.lineTo(right, y);
          ctx.stroke();
          ctx.fillStyle = lvlCol;
          ctx.font = "600 10px SF Mono, monospace";
          ctx.fillText(`${(ratio * 100).toFixed(1)}% ($${lvlPx.toFixed(2)})`, left + 4, y - 3);
        });
        ctx.restore();
      } else if (d.type === "longbox") {
        const a = toPixel(d.p1);
        if (!a) return;
        const yEntry = a.y;
        const yTp = tvState.priceSeries.priceToCoordinate(d.tpPrice);
        const ySl = tvState.priceSeries.priceToCoordinate(d.slPrice);
        if (yTp === null || ySl === null) return;
        const bw = 155;
        ctx.save();
        ctx.fillStyle = "rgba(48, 209, 88, 0.18)";
        ctx.fillRect(a.x, Math.min(yTp, yEntry), bw, Math.abs(yEntry - yTp));
        ctx.strokeStyle = "#30d158";
        ctx.strokeRect(a.x, Math.min(yTp, yEntry), bw, Math.abs(yEntry - yTp));
        ctx.fillStyle = "rgba(255, 69, 58, 0.18)";
        ctx.fillRect(a.x, Math.min(yEntry, ySl), bw, Math.abs(ySl - yEntry));
        ctx.strokeStyle = "#ff453a";
        ctx.strokeRect(a.x, Math.min(yEntry, ySl), bw, Math.abs(ySl - yEntry));
        ctx.fillStyle = "#fff";
        ctx.font = "700 10.5px SF Mono, monospace";
        ctx.fillText(`+3R $${d.tpPrice.toFixed(2)}`, a.x + 6, d.tpPrice >= d.p1.price ? yTp + 12 : yTp - 5);
        ctx.fillText(`-1R $${d.slPrice.toFixed(2)}`, a.x + 6, d.slPrice <= d.p1.price ? ySl - 5 : ySl + 12);
        ctx.restore();
      } else if (d.type === "text") {
        const a = toPixel(d.p1);
        if (!a) return;
        ctx.save();
        const txt = String(d.text || "Note");
        ctx.font = "600 12px Inter, sans-serif";
        const tw = ctx.measureText(txt).width + 14;
        ctx.fillStyle = "rgba(15, 23, 42, 0.88)";
        ctx.strokeStyle = col;
        ctx.lineWidth = isSel ? 2 : 1;
        ctx.beginPath();
        ctx.roundRect(a.x, a.y - 14, tw, 22, 6);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = col;
        ctx.fillText(txt, a.x + 7, a.y + 1);
        ctx.restore();
      } else if (d.type === "ruler") {
        const a = toPixel(d.p1);
        const b = toPixel(d.p2);
        if (!a || !b) return;
        const diff = d.p2.price - d.p1.price;
        const pct = ((diff / d.p1.price) * 100).toFixed(2);
        const bars = Math.abs(Math.round(d.p2.logical - d.p1.logical));
        ctx.save();
        ctx.fillStyle = diff >= 0 ? "rgba(48, 209, 88, 0.14)" : "rgba(255, 69, 58, 0.14)";
        ctx.strokeStyle = diff >= 0 ? "#30d158" : "#ff453a";
        ctx.fillRect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y));
        ctx.strokeRect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x), Math.abs(b.y - a.y));
        ctx.fillStyle = "#0b111e";
        ctx.fillRect(b.x + 6, b.y - 20, 165, 22);
        ctx.fillStyle = diff >= 0 ? "#6ee7b7" : "#fda4af";
        ctx.font = "700 10.5px SF Mono, monospace";
        ctx.fillText(`${diff >= 0 ? "+" : ""}${diff.toFixed(2)} (${pct}%) · ${bars}b`, b.x + 11, b.y - 5);
        ctx.restore();
      }
    });
  }

  function findDrawingNear(x, y) {
    if (!tvState.mainChart || !tvState.priceSeries) return -1;
    for (let i = tvState.drawings.length - 1; i >= 0; i--) {
      const d = tvState.drawings[i];
      if (d.type === "hline") {
        const dy = tvState.priceSeries.priceToCoordinate(d.price);
        if (dy !== null && Math.abs(y - dy) <= 7) return i;
      } else if (d.type === "vline") {
        const dx = tvState.mainChart.timeScale().logicalToCoordinate(d.logical);
        if (dx !== null && Math.abs(x - dx) <= 7) return i;
      } else if (d.p1) {
        const a = toPixel(d.p1);
        const b = d.p2 ? toPixel(d.p2) : a;
        if (!a) continue;
        if (Math.hypot(x - a.x, y - a.y) <= 12) return i;
        if (b && Math.hypot(x - b.x, y - b.y) <= 12) return i;
        if (b && Math.abs((b.y - a.y) * x - (b.x - a.x) * y + b.x * a.y - b.y * a.x) / Math.max(1, Math.hypot(b.y - a.y, b.x - a.x)) <= 7) {
          return i;
        }
      }
    }
    return -1;
  }

  function syncDrawPropsBar() {
    const bar = document.getElementById("tvpDrawPropsBar");
    const delBtn = document.getElementById("btnTvpDelSelected");
    const lbl = document.getElementById("tvpDrawPropLabel");
    if (!bar) return;
    const hasSel = tvState.selectedDrawIdx >= 0 && tvState.drawings[tvState.selectedDrawIdx];
    const show = tvState.tool !== "cursor" || hasSel;
    bar.classList.toggle("hidden", !show);
    if (!show) return;
    const activeObj = hasSel ? tvState.drawings[tvState.selectedDrawIdx] : tvState.drawStyle;
    lbl.textContent = hasSel ? `Selected (${activeObj.type})` : `Draw Style`;
    document.getElementById("tvpDrawColor").value = activeObj.color || "#3b9eff";
    document.getElementById("tvpDrawWidth").value = String(activeObj.lineWidth || 2);
    document.getElementById("tvpDrawLineStyle").value = activeObj.lineStyle || "solid";
    delBtn.classList.toggle("hidden", !hasSel);
  }

  function setDrawingTool(tool) {
    tvState.tool = tool;
    tvState.pendingPt = null;
    if (tool !== "cursor") tvState.selectedDrawIdx = -1;
    document.querySelectorAll("#tvpDrawingTools .tvp-tool-btn[data-tool]").forEach((b) => {
      b.classList.toggle("active", b.dataset.tool === tool);
    });
    const canvas = document.getElementById("tvpDrawCanvas");
    if (canvas) canvas.classList.toggle("drawing-active", tool !== "cursor");
    const st = document.getElementById("tvpDrawStatus");
    if (st) {
      if (tool === "cursor") {
        st.classList.add("hidden");
      } else {
        const hints = {
          trendline: "Trendline: Click start point, then end point on chart",
          ray: "Extended Ray: Click origin, then slope point",
          hline: "Horizontal S/R: Click any price level to place line",
          vline: "Vertical Line: Click any candle bar",
          rect: "Price Zone Box: Click top-left corner, then opposite corner",
          fib: "Fibonacci: Click Swing Low, then Swing High",
          longbox: "3:1 Position Box: Click entry price to draw & sync Trade Ticket",
          text: "Text Note: Click anywhere on chart to type annotation",
          ruler: "Price Ruler: Click start bar, then end bar to measure %",
        };
        st.textContent = hints[tool] || "";
        st.classList.remove("hidden");
      }
    }
    syncDrawPropsBar();
  }

  function bindCanvasInteractions() {
    const canvas = document.getElementById("tvpDrawCanvas");
    if (!canvas || canvas.dataset.bound) return;
    canvas.dataset.bound = "1";

    // Also allow clicking drawings while cursor is active via mainChart wrapper!
    const wrap = document.getElementById("tvpMainWrap");
    if (wrap) {
      wrap.addEventListener("click", (e) => {
        if (tvState.tool !== "cursor") return;
        if (e.target.closest("#tvpOhlcvLegend, #tvpDrawPropsBar, #tvpTextBoxOverlay")) return;
        const rect = canvas.getBoundingClientRect();
        const found = findDrawingNear(e.clientX - rect.left, e.clientY - rect.top);
        tvState.selectedDrawIdx = found;
        syncDrawPropsBar();
        redrawCanvas();
      });
    }

    canvas.addEventListener("click", (e) => {
      if (tvState.replay.pickMode && tvState.data?.candles?.length) {
        const pt = getCanvasMetrics(e.clientX, e.clientY);
        if (pt) {
          const clamped = Math.max(15, Math.min(tvState.data.candles.length - 1, Math.round(pt.logical)));
          tvState.replay.idx = clamped;
          tvState.replay.pickMode = false;
          document.getElementById("tvpDrawCanvas")?.classList.remove("drawing-active");
          document.getElementById("tvpDrawStatus")?.classList.add("hidden");
          updateReplayUi();
          renderTerminalCharts();
        }
        return;
      }
      if (tvState.tool === "cursor") return;
      const pt = getCanvasMetrics(e.clientX, e.clientY);
      if (!pt) return;
      const baseProps = {
        color: tvState.drawStyle.color,
        lineWidth: tvState.drawStyle.lineWidth,
        lineStyle: tvState.drawStyle.lineStyle,
      };

      if (tvState.tool === "hline") {
        tvState.drawings.push({ type: "hline", price: pt.price, ...baseProps, lineStyle: tvState.drawStyle.lineStyle || "dashed" });
        persistDrawings();
        redrawCanvas();
        return;
      }
      if (tvState.tool === "vline") {
        tvState.drawings.push({ type: "vline", logical: pt.logical, ...baseProps });
        persistDrawings();
        redrawCanvas();
        return;
      }
      if (tvState.tool === "text") {
        tvState.pendingTextPt = { logical: pt.logical, price: pt.price, x: pt.x, y: pt.y };
        const box = document.getElementById("tvpTextBoxOverlay");
        const inp = document.getElementById("tvpTextNoteInput");
        box.style.left = `${Math.max(12, Math.min(canvas.clientWidth - 280, pt.x))}px`;
        box.style.top = `${Math.max(12, Math.min(canvas.clientHeight - 44, pt.y - 18))}px`;
        box.classList.remove("hidden");
        inp.value = "";
        inp.focus();
        return;
      }
      if (tvState.tool === "longbox") {
        const atr = tvState.data?.suggested_3to1?.atr14 || pt.price * 0.025;
        const risk = Math.max(pt.price * 0.02, 2.0 * atr);
        const isShort = tvState.side === "SHORT";
        const slPrice = Number((isShort ? pt.price + risk : Math.max(0.01, pt.price - risk)).toFixed(2));
        const tpPrice = Number((isShort ? Math.max(0.01, pt.price - 3.0 * risk) : pt.price + 3.0 * risk).toFixed(2));
        tvState.drawings.push({ type: "longbox", p1: { logical: pt.logical, price: pt.price }, slPrice, tpPrice, ...baseProps });
        document.getElementById("tvpOrdEntry").value = pt.price.toFixed(2);
        document.getElementById("tvpOrdSl").value = slPrice.toFixed(2);
        document.getElementById("tvpOrdTp").value = tpPrice.toFixed(2);
        updateOrderPreview();
        if (tvState.showPlanLines) drawPlanLinesOnChart();
        persistDrawings();
        redrawCanvas();
        return;
      }

      if (!tvState.pendingPt) {
        tvState.pendingPt = { logical: pt.logical, price: pt.price };
        const st = document.getElementById("tvpDrawStatus");
        if (st) st.textContent = `Anchor set @ $${pt.price.toFixed(2)} — click second point`;
      } else {
        tvState.drawings.push({
          type: tvState.tool,
          p1: tvState.pendingPt,
          p2: { logical: pt.logical, price: pt.price },
          ...baseProps,
        });
        tvState.pendingPt = null;
        persistDrawings();
        setDrawingTool(tvState.tool);
        redrawCanvas();
      }
    });
  }

  // =========================================================================
  // TRADINGVIEW INDICATOR PICKER & INPUTS/STYLE MODALS
  // =========================================================================
  function renderIndicatorsPopover() {
    const TVI = window.TVIndicators;
    if (!TVI) return;
    const q = (document.getElementById("tvpIndSearch")?.value || "").trim().toLowerCase();

    // Active Indicators list
    const activeWrap = document.getElementById("tvpActiveIndList");
    if (activeWrap) {
      if (!tvState.activeIndicators.length) {
        activeWrap.innerHTML = `<div class="muted" style="font-size:11px;padding:4px;">No active indicators — click any indicator below to add.</div>`;
      } else {
        activeWrap.innerHTML = tvState.activeIndicators
          .map((ind) => {
            const title = TVI.formatTitle(ind);
            const col = ind.style?.color || "#fff";
            const vis = ind.visible !== false;
            return `
              <div class="tvp-active-ind-row">
                <div style="display:flex;align-items:center;gap:7px;">
                  <span class="tvp-leg-dot" style="background:${col};"></span>
                  <strong style="${vis ? "" : "opacity:0.45;text-decoration:line-through;"}">${title}</strong>
                </div>
                <div class="tvp-leg-actions">
                  <button type="button" class="tvp-leg-btn" data-indact="vis" data-uid="${ind.uid}" title="Show/Hide">${vis ? "👁" : "🚫"}</button>
                  <button type="button" class="tvp-leg-btn" data-indact="cfg" data-uid="${ind.uid}" title="Settings (Numbers & Colors)">⚙</button>
                  <button type="button" class="tvp-leg-btn del" data-indact="del" data-uid="${ind.uid}" title="Remove">✕</button>
                </div>
              </div>`;
          })
          .join("");

        activeWrap.querySelectorAll("button[data-indact]").forEach((btn) => {
          btn.addEventListener("click", () => handleIndRowAction(btn.dataset.indact, btn.dataset.uid));
        });
      }
    }

    // Catalog grid builder
    const renderGrid = (targetId, paneType) => {
      const box = document.getElementById(targetId);
      if (!box) return;
      const items = Object.values(TVI.CATALOG).filter(
        (c) => c.pane === paneType && (!q || c.name.toLowerCase().includes(q) || c.shortName.toLowerCase().includes(q) || c.desc.toLowerCase().includes(q))
      );
      box.innerHTML = items
        .map((c) => {
          const cnt = tvState.activeIndicators.filter((i) => i.type === c.type).length;
          return `
            <button type="button" class="tvp-ind-chk ${cnt > 0 ? "on" : ""}" data-addind="${c.type}" title="${c.desc}">
              <span>+ ${c.shortName}</span>
              ${cnt > 0 ? `<span class="badge badge-pass" style="font-size:9.5px;padding:1px 5px;">${cnt}</span>` : `<span class="muted" style="font-size:10px;">Add</span>`}
            </button>`;
        })
        .join("");
      box.querySelectorAll("button[data-addind]").forEach((btn) => {
        btn.addEventListener("click", () => addIndicatorInstance(btn.dataset.addind));
      });
    };
    renderGrid("tvpCatalogOverlays", "overlay");
    renderGrid("tvpCatalogOscs", "osc");
  }

  function addIndicatorInstance(type) {
    const TVI = window.TVIndicators;
    const def = TVI?.CATALOG?.[type];
    if (!def) return;
    // Rotate default MA colors if user adds multiple EMAs/SMAs!
    const sameCount = tvState.activeIndicators.filter((i) => i.type === type).length;
    const palette = ["#ff9f0a", "#64d2ff", "#bf5af2", "#30d158", "#ffd60a", "#ffffff", "#ff6482", "#0a84ff"];
    const style = { ...def.defaultStyle };
    if (sameCount > 0 && style.color) {
      style.color = palette[sameCount % palette.length];
    }
    const params = { ...def.defaultParams };
    if ((type === "ema" || type === "sma" || type === "wma") && sameCount > 0) {
      const commonPeriods = [20, 9, 50, 200, 100, 13, 21, 55];
      params.length = commonPeriods[sameCount % commonPeriods.length];
    }
    const uid = `ind_${type}_${Date.now()}_${Math.floor(Math.random() * 1000)}`;
    tvState.activeIndicators.push({ uid, type, visible: true, params, style });
    persistIndicators();
    renderIndicatorsPopover();
    renderTerminalCharts();
  }

  function handleIndRowAction(act, uid) {
    const idx = tvState.activeIndicators.findIndex((i) => i.uid === uid);
    if (idx < 0) return;
    if (act === "vis") {
      tvState.activeIndicators[idx].visible = tvState.activeIndicators[idx].visible === false;
      persistIndicators();
      renderIndicatorsPopover();
      renderTerminalCharts();
    } else if (act === "del") {
      tvState.activeIndicators.splice(idx, 1);
      persistIndicators();
      renderIndicatorsPopover();
      renderTerminalCharts();
    } else if (act === "cfg") {
      openIndicatorSettingsModal(uid);
    }
  }

  function renderIndModalBody() {
    const TVI = window.TVIndicators;
    const draft = tvState.editingIndDraft;
    const def = draft ? TVI?.CATALOG?.[draft.type] : null;
    const body = document.getElementById("tvpIndModalBody");
    if (!body || !def || !draft) return;

    document.querySelectorAll("#tvpIndModalTabs .tvp-modal-tab").forEach((t) => {
      t.classList.toggle("active", t.dataset.indtab === tvState.editingIndTab);
    });

    if (tvState.editingIndTab === "inputs") {
      if (!def.paramDefs.length) {
        body.innerHTML = `<div class="muted" style="font-size:12px;">This indicator has no numeric input parameters. Customize its colors in the Style tab.</div>`;
        return;
      }
      body.innerHTML = def.paramDefs
        .map((pd) => {
          const cur = draft.params[pd.key];
          if (pd.type === "bool") {
            return `
              <div class="tvp-form-row">
                <span>${pd.label}</span>
                <input type="checkbox" data-indparam="${pd.key}" data-ptype="bool" ${cur ? "checked" : ""} style="accent-color:#0a84ff;width:17px;height:17px;" />
              </div>`;
          }
          if (pd.type === "select") {
            return `
              <div class="tvp-form-row">
                <span>${pd.label}</span>
                <select class="ctrl-select" data-indparam="${pd.key}" data-ptype="select">
                  ${pd.options.map((o) => `<option value="${o}" ${cur === o ? "selected" : ""}>${o.toUpperCase()}</option>`).join("")}
                </select>
              </div>`;
          }
          return `
            <div class="tvp-form-row">
              <span>${pd.label}</span>
              <input type="number" class="ctrl-input mono" data-indparam="${pd.key}" data-ptype="${pd.type}" value="${cur}" min="${pd.min}" max="${pd.max}" step="${pd.step}" style="width:110px;text-align:right;" />
            </div>`;
        })
        .join("");

      body.querySelectorAll("[data-indparam]").forEach((el) => {
        el.addEventListener("input", () => {
          const k = el.dataset.indparam;
          if (el.dataset.ptype === "bool") draft.params[k] = el.checked;
          else if (el.dataset.ptype === "int") draft.params[k] = Math.max(parseInt(el.min || 1, 10), parseInt(el.value || 1, 10) || 1);
          else if (el.dataset.ptype === "float") draft.params[k] = parseFloat(el.value) || 0.1;
          else draft.params[k] = el.value;
        });
        el.addEventListener("change", () => {
          const k = el.dataset.indparam;
          if (el.dataset.ptype === "bool") draft.params[k] = el.checked;
          else if (el.dataset.ptype === "select") draft.params[k] = el.value;
        });
      });
    } else {
      // Style & Colors Tab
      const swatchesHtml = (sKey, curVal) =>
        TVI.SWATCHES.map((sw) => `<button type="button" class="tvp-swatch-btn ${String(curVal).toLowerCase() === sw ? "active" : ""}" data-swkey="${sKey}" data-swcol="${sw}" style="background:${sw};"></button>`).join("");

      const colorRows = def.styleDefs
        .map((sd) => {
          const cur = draft.style[sd.key] || "#0a84ff";
          return `
            <div class="tvp-form-row" style="flex-direction:column;align-items:stretch;gap:7px;">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span>${sd.label}</span>
                <div class="tvp-style-pair">
                  <input type="color" class="tvp-color-inp" data-indstyle="${sd.key}" value="${cur.startsWith("#") ? cur : "#0a84ff"}" />
                  <span class="mono muted" style="font-size:11px;" id="lblStyleHex_${sd.key}">${cur}</span>
                </div>
              </div>
              <div class="tvp-mini-swatches">${swatchesHtml(sd.key, cur)}</div>
            </div>`;
        })
        .join("");

      const lw = Number(draft.style.lineWidth || 2);
      const ls = Number(draft.style.lineStyle || 0);
      body.innerHTML = `
        ${colorRows}
        <div class="tvp-form-row">
          <span>Line Thickness</span>
          <select class="ctrl-select" id="tvpIndStyleWidth">
            ${[1, 2, 3, 4].map((w) => `<option value="${w}" ${lw === w ? "selected" : ""}>${w} px</option>`).join("")}
          </select>
        </div>
        <div class="tvp-form-row">
          <span>Line Style</span>
          <select class="ctrl-select" id="tvpIndStyleDash">
            <option value="0" ${ls === 0 ? "selected" : ""}>Solid Line</option>
            <option value="2" ${ls === 2 ? "selected" : ""}>Dashed Line</option>
            <option value="1" ${ls === 1 ? "selected" : ""}>Dotted Line</option>
          </select>
        </div>
      `;

      body.querySelectorAll("input[data-indstyle]").forEach((inp) => {
        inp.addEventListener("input", () => {
          draft.style[inp.dataset.indstyle] = inp.value;
          const hexLbl = document.getElementById(`lblStyleHex_${inp.dataset.indstyle}`);
          if (hexLbl) hexLbl.textContent = inp.value;
        });
      });
      body.querySelectorAll("button[data-swkey]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const k = btn.dataset.swkey;
          draft.style[k] = btn.dataset.swcol;
          renderIndModalBody();
        });
      });
      document.getElementById("tvpIndStyleWidth").addEventListener("change", (e) => {
        draft.style.lineWidth = parseInt(e.target.value, 10) || 2;
      });
      document.getElementById("tvpIndStyleDash").addEventListener("change", (e) => {
        draft.style.lineStyle = parseInt(e.target.value, 10) || 0;
      });
    }
  }

  function openIndicatorSettingsModal(uid) {
    const orig = tvState.activeIndicators.find((i) => i.uid === uid);
    const def = orig ? window.TVIndicators?.CATALOG?.[orig.type] : null;
    if (!orig || !def) return;
    tvState.editingIndUid = uid;
    tvState.editingIndDraft = JSON.parse(JSON.stringify(orig));
    tvState.editingIndTab = "inputs";
    document.getElementById("tvpIndModalTitle").textContent = `${def.name} Settings`;
    renderIndModalBody();
    document.getElementById("tvpIndSettingsModal").classList.remove("hidden");
  }

  function renderChartSettingsModalBody() {
    const cfg = tvState.chartSettings;
    const body = document.getElementById("tvpChartModalBody");
    if (!body) return;
    document.querySelectorAll("#tvpChartModalTabs .tvp-modal-tab").forEach((t) => {
      t.classList.toggle("active", t.dataset.cmtab === tvState.chartModalTab);
    });

    if (tvState.chartModalTab === "symbol") {
      body.innerHTML = `
        <div class="tvp-form-row">
          <span>Bullish Candle / Bar Color</span>
          <input type="color" class="tvp-color-inp" data-cmkey="upColor" value="${cfg.upColor}" />
        </div>
        <div class="tvp-form-row">
          <span>Bearish Candle / Bar Color</span>
          <input type="color" class="tvp-color-inp" data-cmkey="downColor" value="${cfg.downColor}" />
        </div>
        <div class="tvp-form-row">
          <span>Wick Up Color</span>
          <input type="color" class="tvp-color-inp" data-cmkey="wickUpColor" value="${cfg.wickUpColor}" />
        </div>
        <div class="tvp-form-row">
          <span>Wick Down Color</span>
          <input type="color" class="tvp-color-inp" data-cmkey="wickDownColor" value="${cfg.wickDownColor}" />
        </div>
        <div class="tvp-form-row">
          <span>Show Candle Borders</span>
          <input type="checkbox" data-cmbool="borderVisible" ${cfg.borderVisible ? "checked" : ""} style="accent-color:#0a84ff;width:17px;height:17px;" />
        </div>
        <div class="tvp-form-row">
          <span>Last Price Horizontal Line</span>
          <input type="checkbox" data-cmbool="showLastPriceLine" ${cfg.showLastPriceLine !== false ? "checked" : ""} style="accent-color:#0a84ff;width:17px;height:17px;" />
        </div>
      `;
    } else {
      body.innerHTML = `
        <div class="tvp-form-row">
          <span>Chart Canvas Background</span>
          <input type="color" class="tvp-color-inp" data-cmkey="bgColor" value="${cfg.bgColor}" />
        </div>
        <div class="tvp-form-row">
          <span>Show Grid Lines</span>
          <input type="checkbox" data-cmbool="showGrid" ${cfg.showGrid !== false ? "checked" : ""} style="accent-color:#0a84ff;width:17px;height:17px;" />
        </div>
        <div class="tvp-form-row">
          <span>Grid Line Color</span>
          <input type="color" class="tvp-color-inp" data-cmkey="gridColor" value="${cfg.gridColor.startsWith("#") ? cfg.gridColor : "#1e293b"}" />
        </div>
        <div class="tvp-form-row">
          <span>Scale Text Color</span>
          <input type="color" class="tvp-color-inp" data-cmkey="textColor" value="${cfg.textColor}" />
        </div>
        <div class="tvp-form-row">
          <span>Crosshair Snapping</span>
          <select class="ctrl-select" id="cmCrosshairMode">
            <option value="0" ${cfg.crosshairMode === 0 ? "selected" : ""}>Free Normal Crosshair</option>
            <option value="1" ${cfg.crosshairMode === 1 ? "selected" : ""}>Magnet Snap to OHLC</option>
          </select>
        </div>
        <div class="tvp-form-row">
          <span>Price Scale Mode</span>
          <select class="ctrl-select" id="cmScaleMode">
            <option value="0" ${cfg.scaleMode === 0 ? "selected" : ""}>Normal Price Scale</option>
            <option value="1" ${cfg.scaleMode === 1 ? "selected" : ""}>Logarithmic (log)</option>
            <option value="2" ${cfg.scaleMode === 2 ? "selected" : ""}>Percentage (%)</option>
          </select>
        </div>
      `;
    }

    body.querySelectorAll("input[data-cmkey]").forEach((inp) => {
      inp.addEventListener("input", () => {
        tvState.chartSettings[inp.dataset.cmkey] = inp.value;
        persistChartSettings();
        renderTerminalCharts();
      });
    });
    body.querySelectorAll("input[data-cmbool]").forEach((inp) => {
      inp.addEventListener("change", () => {
        tvState.chartSettings[inp.dataset.cmbool] = inp.checked;
        persistChartSettings();
        renderTerminalCharts();
      });
    });
    const cmCross = document.getElementById("cmCrosshairMode");
    if (cmCross) {
      cmCross.addEventListener("change", () => {
        tvState.chartSettings.crosshairMode = parseInt(cmCross.value, 10) || 0;
        persistChartSettings();
        renderTerminalCharts();
      });
    }
    const cmScale = document.getElementById("cmScaleMode");
    if (cmScale) {
      cmScale.addEventListener("change", () => {
        tvState.chartSettings.scaleMode = parseInt(cmScale.value, 10) || 0;
        persistChartSettings();
        syncBottomScaleButtons();
        renderTerminalCharts();
      });
    }
  }

  function syncBottomScaleButtons() {
    const mode = tvState.compareList.length ? 2 : tvState.chartSettings.scaleMode;
    document.getElementById("btnTvpScalePct")?.classList.toggle("active", mode === 2);
    document.getElementById("btnTvpScaleLog")?.classList.toggle("active", mode === 1);
    document.getElementById("btnTvpScaleAuto")?.classList.toggle("active", tvState.chartSettings.autoScale !== false);
  }

  // =========================================================================
  // RENDER MAIN CHART + DYNAMIC CUSTOMIZABLE OVERLAYS + OSCILLATOR PANES
  // =========================================================================
  function destroyCharts() {
    if (tvState.mainChart) {
      try { tvState.mainChart.remove(); } catch (_) {}
      tvState.mainChart = null;
    }
    tvState.priceSeries = null;
    tvState.compareSeriesMap = {};
    tvState.indReadouts = {};
    tvState.planLines = [];
    tvState.alertLines = [];
    tvState.oscCharts.forEach((c) => {
      try { c.remove(); } catch (_) {}
    });
    tvState.oscCharts = [];
    const mainEl = document.getElementById("tvpMainChart");
    if (mainEl) mainEl.innerHTML = "";
    const oscEl = document.getElementById("tvpOscContainer");
    if (oscEl) oscEl.innerHTML = "";
  }

  function formatReadoutVal(v, dec = 2) {
    if (v == null || Number.isNaN(v)) return "—";
    if (Math.abs(v) >= 1e9) return `${(v / 1e9).toFixed(2)}B`;
    if (Math.abs(v) >= 1e6) return `${(v / 1e6).toFixed(2)}M`;
    if (Math.abs(v) >= 1e3) return `${(v / 1e3).toFixed(1)}K`;
    return Number(v).toFixed(dec);
  }

  function buildOverlayLegendRows() {
    const TVI = window.TVIndicators;
    const listEl = document.getElementById("tvpOverlayLegendList");
    if (!listEl || !TVI) return;
    const overlays = tvState.activeIndicators.filter((i) => TVI.CATALOG[i.type]?.pane === "overlay");
    listEl.innerHTML = overlays
      .map((ind) => {
        const vis = ind.visible !== false;
        const col = ind.style?.color || "#fff";
        return `
          <div class="tvp-leg-ind-row ${vis ? "" : "dim"}" data-leguid="${ind.uid}">
            <span class="tvp-leg-dot" style="background:${col};"></span>
            <span style="font-weight:600;cursor:pointer;" class="tvp-leg-name">${TVI.formatTitle(ind)}</span>
            <span class="mono" style="color:${col};" id="tvpVal_${ind.uid}">—</span>
            <span class="tvp-leg-actions">
              <button type="button" class="tvp-leg-btn" data-indact="vis" data-uid="${ind.uid}" title="Toggle Visibility">${vis ? "👁" : "🚫"}</button>
              <button type="button" class="tvp-leg-btn" data-indact="cfg" data-uid="${ind.uid}" title="Inputs &amp; Colors">⚙</button>
              <button type="button" class="tvp-leg-btn del" data-indact="del" data-uid="${ind.uid}" title="Remove">✕</button>
            </span>
          </div>`;
      })
      .join("");

    listEl.querySelectorAll("button[data-indact]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        handleIndRowAction(btn.dataset.indact, btn.dataset.uid);
      });
    });
    listEl.querySelectorAll(".tvp-leg-name").forEach((sp) => {
      sp.addEventListener("dblclick", () => {
        const uid = sp.closest("[data-leguid]")?.dataset?.leguid;
        if (uid) openIndicatorSettingsModal(uid);
      });
    });

    // Compare legend chips
    const cmpBox = document.getElementById("tvpCompareChips");
    if (cmpBox) {
      cmpBox.innerHTML = tvState.compareList
        .map((c) => `
          <span class="tvp-compare-chip">
            <span class="tvp-leg-dot" style="background:${c.color};"></span>
            <strong>vs ${c.symbol}</strong>
            <button type="button" class="tvp-leg-btn del" data-rmcmp="${c.symbol}" title="Remove Compare">✕</button>
          </span>`)
        .join("");
      cmpBox.querySelectorAll("button[data-rmcmp]").forEach((b) => {
        b.addEventListener("click", () => {
          tvState.compareList = tvState.compareList.filter((x) => x.symbol !== b.dataset.rmcmp);
          syncBottomScaleButtons();
          renderTerminalCharts();
        });
      });
    }
  }

  function renderTerminalCharts() {
    const d = tvState.data;
    const TVI = window.TVIndicators;
    if (!d || !window.LightweightCharts || !TVI || !d.candles?.length) return;

    destroyCharts();
    const LWC = window.LightweightCharts;
    const cfg = tvState.chartSettings;
    const container = document.getElementById("tvpMainChart");
    const gridCol = cfg.showGrid !== false ? (cfg.gridColor.startsWith("#") ? hexToRgba(cfg.gridColor, 0.25) : cfg.gridColor) : "transparent";
    const effScaleMode = tvState.compareList.length ? 2 : (cfg.scaleMode || 0);

    const stage = document.getElementById("tvpStageArea");
    if (stage) stage.style.background = cfg.bgColor;

    const wrapEl = document.getElementById("tvpMainWrap");
    const chartH = Math.max(280, wrapEl?.clientHeight || 430);
    const mainChart = LWC.createChart(container, {
      width: container.clientWidth,
      height: chartH,
      layout: { attributionLogo: false, background: { color: cfg.bgColor }, textColor: cfg.textColor },
      grid: { vertLines: { color: gridCol }, horzLines: { color: gridCol } },
      crosshair: { mode: cfg.crosshairMode === 1 ? LWC.CrosshairMode.Magnet : LWC.CrosshairMode.Normal },
      rightPriceScale: {
        borderColor: "rgba(255,255,255,0.1)",
        mode: effScaleMode,
        autoScale: cfg.autoScale !== false,
      },
      timeScale: { borderColor: "rgba(255,255,255,0.1)", timeVisible: d.is_intraday, secondsVisible: false },
    });
    tvState.mainChart = mainChart;

    // Support Bar Replay candle slicing cleanly
    const effCandles = tvState.replay.active && tvState.replay.idx >= 0
      ? d.candles.slice(0, tvState.replay.idx + 1)
      : d.candles;
    const effVolume = tvState.replay.active && tvState.replay.idx >= 0
      ? (d.volume || []).slice(0, tvState.replay.idx + 1)
      : (d.volume || []);
    if (!effCandles.length) return;

    // Candle/Bar Price Series
    const displayCandles = tvState.style === "heikin" ? TVI.computeHeikinAshi(effCandles) : effCandles;
    let pSeries;
    if (tvState.style === "bars") {
      pSeries = mainChart.addBarSeries({
        upColor: cfg.upColor,
        downColor: cfg.downColor,
        priceLineVisible: cfg.showLastPriceLine !== false,
      });
      pSeries.setData(displayCandles);
    } else if (tvState.style === "line") {
      pSeries = mainChart.addLineSeries({
        color: "#3b9eff",
        lineWidth: 2,
        priceLineVisible: cfg.showLastPriceLine !== false,
      });
      pSeries.setData(effCandles.map((c) => ({ time: c.time, value: c.close })));
    } else if (tvState.style === "area") {
      pSeries = mainChart.addAreaSeries({
        lineColor: "#3b9eff",
        topColor: "rgba(10,132,255,0.34)",
        bottomColor: "rgba(10,132,255,0.02)",
        lineWidth: 2,
        priceLineVisible: cfg.showLastPriceLine !== false,
      });
      pSeries.setData(effCandles.map((c) => ({ time: c.time, value: c.close })));
    } else if (tvState.style === "hollow") {
      pSeries = mainChart.addCandlestickSeries({
        upColor: "transparent",
        downColor: cfg.downColor,
        borderUpColor: cfg.upColor,
        borderDownColor: cfg.downColor,
        wickUpColor: cfg.wickUpColor,
        wickDownColor: cfg.wickDownColor,
        priceLineVisible: cfg.showLastPriceLine !== false,
      });
      pSeries.setData(displayCandles);
    } else {
      pSeries = mainChart.addCandlestickSeries({
        upColor: cfg.upColor,
        downColor: cfg.downColor,
        borderVisible: Boolean(cfg.borderVisible),
        borderUpColor: cfg.upColor,
        borderDownColor: cfg.downColor,
        wickUpColor: cfg.wickUpColor,
        wickDownColor: cfg.wickDownColor,
        priceLineVisible: cfg.showLastPriceLine !== false,
      });
      pSeries.setData(displayCandles);
    }
    tvState.priceSeries = pSeries;

    // Combine Earnings Markers + Logged Journal/Bot Trade Markers
    const maxCandleT = effCandles[effCandles.length - 1].time;
    const allMarkers = [];
    if (tvState.showEarnings && d.markers?.length) {
      d.markers.forEach((m) => {
        if (String(m.time) <= String(maxCandleT)) allMarkers.push(m);
      });
    }
    if (tvState.showTrades && tvState.journalTradesCache?.length && effCandles.length) {
      const timeArr = effCandles.map((c) => c.time);
      const findNearestT = (isoStr) => {
        if (!isoStr || d.is_intraday) return null;
        const dPart = String(isoStr).slice(0, 10);
        return timeArr.find((t) => String(t) >= dPart) || timeArr[timeArr.length - 1];
      };
      tvState.journalTradesCache
        .filter((tr) => String(tr.ticker || "").toUpperCase() === d.symbol)
        .forEach((tr) => {
          const tEntry = findNearestT(tr.opened_at);
          if (tEntry && String(tEntry) <= String(maxCandleT)) {
            const roleTag = tr.trader_role === "USER" ? "YOU" : tr.trader_role === "SUGGESTED" ? "MACRO" : "BOT";
            allMarkers.push({
              time: tEntry,
              position: tr.side === "SHORT" ? "aboveBar" : "belowBar",
              color: "#38bdf8",
              shape: tr.side === "SHORT" ? "arrowDown" : "arrowUp",
              text: `${roleTag} BUY $${Number(tr.entry_price).toFixed(2)}`,
            });
          }
          if (tr.status !== "OPEN" && tr.closed_at && tr.exit_price) {
            const tExit = findNearestT(tr.closed_at);
            if (tExit && String(tExit) <= String(maxCandleT)) {
              const won = Number(tr.realized_pnl || 0) > 0;
              allMarkers.push({
                time: tExit,
                position: "aboveBar",
                color: won ? "#30d158" : "#ff453a",
                shape: won ? "circle" : "square",
                text: `EXIT $${Number(tr.exit_price).toFixed(2)} (${won ? "+" : ""}$${Number(tr.realized_pnl || 0).toFixed(0)})`,
              });
            }
          }
        });
    }
    if (allMarkers.length) {
      allMarkers.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
      try { pSeries.setMarkers(allMarkers); } catch (_) {}
    }

    // Comparison Symbols
    tvState.compareList.forEach((cmp) => {
      if (cmp.candles?.length) {
        const cs = mainChart.addLineSeries({ color: cmp.color || "#ffd60a", lineWidth: 2, title: cmp.symbol });
        cs.setData(cmp.candles.map((c) => ({ time: c.time, value: c.close })));
        tvState.compareSeriesMap[cmp.symbol] = cs;
      }
    });

    // Plot Every Active Overlay Indicator Dynamically Using Custom Numbers & Colors
    buildOverlayLegendRows();
    const volInd = tvState.activeIndicators.find((i) => i.type === "volume");
    let volSeriesMain = null;

    tvState.activeIndicators
      .filter((i) => TVI.CATALOG[i.type]?.pane === "overlay" && i.visible !== false)
      .forEach((ind) => {
        if (ind.type === "vp") {
          tvState.indReadouts[ind.uid] = { lastText: "Right Edge", read: () => "Vol Profile" };
          return;
        }
        const res = TVI.computeSeries(ind.type, ind.params, effCandles, effVolume);
        const st = ind.style || {};
        const lw = Number(st.lineWidth || 2);
        const ls = Number(st.lineStyle || 0);

        if (ind.type === "volume") {
          const hist = mainChart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "vol_scale" });
          mainChart.priceScale("vol_scale").applyOptions({ scaleMargins: { top: 0.82, bottom: 0.0 } });
          hist.setData(
            (res.bars || []).map((b) => ({
              time: b.time,
              value: b.value,
              color: b.isUp ? hexToRgba(st.color || "#30d158", 0.55) : hexToRgba(st.color2 || "#ff453a", 0.55),
            }))
          );
          volSeriesMain = hist;
          if (res.ma?.length) {
            const vma = mainChart.addLineSeries({
              color: st.color3 || "#ffd60a", lineWidth: lw, lineStyle: ls,
              priceScaleId: "vol_scale", priceLineVisible: false, lastValueVisible: false,
            });
            vma.setData(res.ma);
          }
          tvState.indReadouts[ind.uid] = {
            lastText: formatReadoutVal(res.bars?.[res.bars.length - 1]?.value, 0),
            read: (param) => {
              const v = param.seriesData.get(hist);
              return v?.value != null ? formatReadoutVal(v.value, 0) : null;
            },
          };
        } else if (ind.type === "supertrend") {
          const sBull = mainChart.addLineSeries({ color: st.color || "#30d158", lineWidth: lw, lineStyle: ls, priceLineVisible: false, lastValueVisible: false });
          const sBear = mainChart.addLineSeries({ color: st.color2 || "#ff453a", lineWidth: lw, lineStyle: ls, priceLineVisible: false, lastValueVisible: false });
          sBull.setData(res.bull || []);
          sBear.setData(res.bear || []);
          const lastBull = [...(res.bull || [])].reverse().find((x) => x.value != null);
          const lastBear = [...(res.bear || [])].reverse().find((x) => x.value != null);
          const lastSt = (res.bull?.[res.bull.length - 1]?.value != null ? lastBull : lastBear);
          tvState.indReadouts[ind.uid] = {
            lastText: formatReadoutVal(lastSt?.value),
            read: (param) => {
              const b1 = param.seriesData.get(sBull);
              const b2 = param.seriesData.get(sBear);
              const val = b1?.value ?? b2?.value;
              return val != null ? formatReadoutVal(val) : null;
            },
          };
        } else if (ind.type === "bb" || ind.type === "donchian") {
          const su = mainChart.addLineSeries({ color: st.color || "#5e5ce6", lineWidth: lw, lineStyle: ls, priceLineVisible: false, lastValueVisible: false });
          const sm = mainChart.addLineSeries({ color: st.color2 || "#ff9f0a", lineWidth: lw, lineStyle: 2, priceLineVisible: false, lastValueVisible: false });
          const sl = mainChart.addLineSeries({ color: st.color3 || st.color || "#5e5ce6", lineWidth: lw, lineStyle: ls, priceLineVisible: false, lastValueVisible: false });
          su.setData(res.upper || []);
          sm.setData(res.middle || []);
          sl.setData(res.lower || []);
          tvState.indReadouts[ind.uid] = {
            lastText: `${formatReadoutVal(res.upper?.[res.upper.length - 1]?.value)} / ${formatReadoutVal(res.lower?.[res.lower.length - 1]?.value)}`,
            read: (param) => {
              const vu = param.seriesData.get(su);
              const vl = param.seriesData.get(sl);
              return vu?.value != null ? `${formatReadoutVal(vu.value)} / ${formatReadoutVal(vl?.value)}` : null;
            },
          };
        } else if (ind.type === "ichimoku") {
          const s1 = mainChart.addLineSeries({ color: st.color || "#ff453a", lineWidth: lw, priceLineVisible: false, lastValueVisible: false });
          const s2 = mainChart.addLineSeries({ color: st.color2 || "#0a84ff", lineWidth: lw, priceLineVisible: false, lastValueVisible: false });
          const s3 = mainChart.addLineSeries({ color: hexToRgba(st.color3 || "#30d158", 0.7), lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
          const s4 = mainChart.addLineSeries({ color: hexToRgba(st.color4 || "#ff9f0a", 0.7), lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
          s1.setData(res.tenkan || []);
          s2.setData(res.kijun || []);
          s3.setData(res.spanA || []);
          s4.setData(res.spanB || []);
          tvState.indReadouts[ind.uid] = {
            lastText: formatReadoutVal(res.tenkan?.[res.tenkan.length - 1]?.value),
            read: (param) => {
              const v = param.seriesData.get(s1);
              return v?.value != null ? formatReadoutVal(v.value) : null;
            },
          };
        } else if (ind.type === "vwap") {
          const sm = mainChart.addLineSeries({ color: st.color || "#ffd60a", lineWidth: lw, lineStyle: ls, priceLineVisible: false, lastValueVisible: false });
          sm.setData(res.main || []);
          if (res.upper?.length) {
            const su = mainChart.addLineSeries({ color: st.color2 || "#64d2ff", lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false });
            const sl = mainChart.addLineSeries({ color: st.color2 || "#64d2ff", lineWidth: 1, lineStyle: 2, priceLineVisible: false, lastValueVisible: false });
            su.setData(res.upper);
            sl.setData(res.lower);
          }
          tvState.indReadouts[ind.uid] = {
            lastText: formatReadoutVal(res.main?.[res.main.length - 1]?.value),
            read: (param) => {
              const v = param.seriesData.get(sm);
              return v?.value != null ? formatReadoutVal(v.value) : null;
            },
          };
        } else if (res.main?.length) {
          const s = mainChart.addLineSeries({ color: st.color || "#ff9f0a", lineWidth: lw, lineStyle: ls, priceLineVisible: false, lastValueVisible: false });
          s.setData(res.main);
          tvState.indReadouts[ind.uid] = {
            lastText: formatReadoutVal(res.main[res.main.length - 1]?.value),
            read: (param) => {
              const v = param.seriesData.get(s);
              return v?.value != null ? formatReadoutVal(v.value) : null;
            },
          };
        }
      });

    // Seed overlay readouts initially
    Object.entries(tvState.indReadouts).forEach(([uid, ro]) => {
      const el = document.getElementById(`tvpVal_${uid}`);
      if (el) el.textContent = ro.lastText;
    });

    if (tvState.showPlanLines) drawPlanLinesOnChart();
    drawAlertLinesOnChart();

    // Update main legend OHLCV + overlay live readouts on crosshair
    const lastC = displayCandles[displayCandles.length - 1];
    const lastV = effVolume[effVolume.length - 1];
    const updateLegend = (bar, volVal) => {
      if (!bar) return;
      const pct = bar.open ? (((bar.close - bar.open) / bar.open) * 100).toFixed(2) : "0.00";
      const cls = bar.close >= bar.open ? "text-emerald" : "text-rose";
      const vFmt = volVal != null ? `${(volVal / 1e6).toFixed(2)}M` : "—";
      document.getElementById("tvpLegTitle").textContent = `${d.symbol} · ${d.timeframe.toUpperCase()}${tvState.style === "heikin" ? " (HA)" : ""}`;
      document.getElementById("tvpLegOhlc").innerHTML = `O ${bar.open} H ${bar.high} L ${bar.low} C <span class="${cls}">${bar.close} (${pct >= 0 ? "+" : ""}${pct}%)</span> · Vol ${vFmt}`;
    };
    updateLegend(lastC, lastV?.value);

    // Lower Stackable Oscillator Panes with Live Readout + 👁 ⚙ ✕ Actions
    const oscWrap = document.getElementById("tvpOscContainer");
    const oscReadouts = [];
    tvState.activeIndicators
      .filter((i) => TVI.CATALOG[i.type]?.pane === "osc")
      .forEach((ind) => {
        const st = ind.style || {};
        const p = { ...TVI.CATALOG[ind.type].defaultParams, ...(ind.params || {}) };
        const vis = ind.visible !== false;
        const paneBox = document.createElement("div");
        paneBox.className = "tvp-osc-pane";
        paneBox.style.height = vis ? "128px" : "30px";

        const hdr = document.createElement("div");
        hdr.className = "tvp-osc-hdr";
        hdr.innerHTML = `
          <span class="tvp-leg-dot" style="background:${st.color || "#bf5af2"};"></span>
          <span class="tvp-leg-name" style="cursor:pointer;${vis ? "" : "opacity:0.5;text-decoration:line-through;"}">${TVI.formatTitle(ind)}</span>
          <span class="mono" style="color:${st.color || "#bf5af2"};" id="tvpVal_${ind.uid}">—</span>
          <span class="tvp-leg-actions">
            <button type="button" class="tvp-leg-btn" data-indact="vis" data-uid="${ind.uid}" title="Show/Hide">${vis ? "👁" : "🚫"}</button>
            <button type="button" class="tvp-leg-btn" data-indact="cfg" data-uid="${ind.uid}" title="Settings (Numbers & Colors)">⚙</button>
            <button type="button" class="tvp-leg-btn del" data-indact="del" data-uid="${ind.uid}" title="Remove">✕</button>
          </span>`;
        hdr.querySelectorAll("button[data-indact]").forEach((btn) => {
          btn.addEventListener("click", () => handleIndRowAction(btn.dataset.indact, btn.dataset.uid));
        });
        hdr.querySelector(".tvp-leg-name")?.addEventListener("dblclick", () => openIndicatorSettingsModal(ind.uid));
        paneBox.appendChild(hdr);
        oscWrap.appendChild(paneBox);

        if (!vis) return;

        const ch = LWC.createChart(paneBox, {
          width: paneBox.clientWidth || container.clientWidth,
          height: 128,
          layout: { attributionLogo: false, background: { color: cfg.bgColor }, textColor: cfg.textColor },
          grid: { vertLines: { color: gridCol }, horzLines: { color: gridCol } },
          rightPriceScale: { borderColor: "rgba(255,255,255,0.08)" },
          timeScale: { visible: false },
        });
        const res = TVI.computeSeries(ind.type, p, effCandles, effVolume);
        const lw = Number(st.lineWidth || 2);
        const ls = Number(st.lineStyle || 0);
        let readLast = "—";
        let readCross = null;

        if (ind.type === "macd") {
          const hs = ch.addHistogramSeries({});
          hs.setData((res.hist || []).map((x) => ({ time: x.time, value: x.value, color: x.pos ? (st.color3 || "#30d158") : (st.color4 || "#ff453a") })));
          const s1 = ch.addLineSeries({ color: st.color || "#0a84ff", lineWidth: lw, lineStyle: ls });
          const s2 = ch.addLineSeries({ color: st.color2 || "#ff9f0a", lineWidth: lw, lineStyle: ls });
          s1.setData(res.macd || []);
          s2.setData(res.signal || []);
          readLast = `${formatReadoutVal(res.macd?.[res.macd.length - 1]?.value)} / ${formatReadoutVal(res.signal?.[res.signal.length - 1]?.value)}`;
          readCross = (param) => {
            const v1 = param.seriesData.get(s1);
            const v2 = param.seriesData.get(s2);
            return v1?.value != null ? `${formatReadoutVal(v1.value)} / ${formatReadoutVal(v2?.value)}` : null;
          };
        } else if (ind.type === "stoch") {
          const sk = ch.addLineSeries({ color: st.color || "#0a84ff", lineWidth: lw, lineStyle: ls });
          const sd = ch.addLineSeries({ color: st.color2 || "#ff9f0a", lineWidth: lw, lineStyle: ls });
          sk.setData(res.k || []);
          sd.setData(res.d || []);
          if (p.obLevel != null) sk.createPriceLine({ price: Number(p.obLevel), color: "rgba(255,69,58,0.45)", lineStyle: 2, lineWidth: 1 });
          if (p.osLevel != null) sk.createPriceLine({ price: Number(p.osLevel), color: "rgba(48,209,88,0.45)", lineStyle: 2, lineWidth: 1 });
          readLast = `${formatReadoutVal(res.k?.[res.k.length - 1]?.value)} / ${formatReadoutVal(res.d?.[res.d.length - 1]?.value)}`;
          readCross = (param) => {
            const vk = param.seriesData.get(sk);
            return vk?.value != null ? formatReadoutVal(vk.value) : null;
          };
        } else if (ind.type === "adx") {
          const s1 = ch.addLineSeries({ color: st.color || "#ffffff", lineWidth: lw, lineStyle: ls });
          const s2 = ch.addLineSeries({ color: st.color2 || "#30d158", lineWidth: Math.max(1, lw - 0.5) });
          const s3 = ch.addLineSeries({ color: st.color3 || "#ff453a", lineWidth: Math.max(1, lw - 0.5) });
          s1.setData(res.adx || []);
          s2.setData(res.diPlus || []);
          s3.setData(res.diMinus || []);
          readLast = `${formatReadoutVal(res.adx?.[res.adx.length - 1]?.value)}`;
          readCross = (param) => {
            const va = param.seriesData.get(s1);
            return va?.value != null ? formatReadoutVal(va.value) : null;
          };
        } else {
          const s = ch.addLineSeries({ color: st.color || "#bf5af2", lineWidth: lw, lineStyle: ls });
          s.setData(res.main || []);
          if (res.ma?.length) {
            const smaS = ch.addLineSeries({ color: st.color2 || "#ffd60a", lineWidth: 1.5 });
            smaS.setData(res.ma);
          }
          if (p.obLevel != null) s.createPriceLine({ price: Number(p.obLevel), color: hexToRgba(st.color3 || "#ff453a", 0.55), lineStyle: 2, lineWidth: 1 });
          if (p.osLevel != null) s.createPriceLine({ price: Number(p.osLevel), color: hexToRgba(st.color4 || "#30d158", 0.55), lineStyle: 2, lineWidth: 1 });
          readLast = formatReadoutVal(res.main?.[res.main.length - 1]?.value);
          readCross = (param) => {
            const v = param.seriesData.get(s);
            return v?.value != null ? formatReadoutVal(v.value) : null;
          };
        }

        const vEl = document.getElementById(`tvpVal_${ind.uid}`);
        if (vEl) vEl.textContent = readLast;
        if (readCross) oscReadouts.push({ uid: ind.uid, lastText: readLast, read: readCross });
        tvState.oscCharts.push(ch);
      });

    // Crosshair sync across Legend, Overlays & Oscillator Headers
    mainChart.subscribeCrosshairMove((param) => {
      if (!param || !param.time) {
        updateLegend(lastC, lastV?.value);
        Object.entries(tvState.indReadouts).forEach(([uid, ro]) => {
          const el = document.getElementById(`tvpVal_${uid}`);
          if (el) el.textContent = ro.lastText;
        });
        oscReadouts.forEach((ro) => {
          const el = document.getElementById(`tvpVal_${ro.uid}`);
          if (el) el.textContent = ro.lastText;
        });
        return;
      }
      const b = param.seriesData.get(pSeries);
      const v = volSeriesMain ? param.seriesData.get(volSeriesMain) : null;
      if (b && b.open != null) updateLegend(b, v?.value);
      else if (b && b.value != null) updateLegend({ open: b.value, high: b.value, low: b.value, close: b.value }, v?.value);

      Object.entries(tvState.indReadouts).forEach(([uid, ro]) => {
        const el = document.getElementById(`tvpVal_${uid}`);
        const txt = ro.read?.(param);
        if (el && txt != null) el.textContent = txt;
      });
    });

    // Bidirectional Sync of Zoom & Pan across Main + All Oscillator Panes + Canvas Drawings
    const syncRange = (sourceChart, range) => {
      if (tvState.syncingRange || !range) return;
      tvState.syncingRange = true;
      try {
        [mainChart, ...tvState.oscCharts].forEach((c) => {
          if (c !== sourceChart) c.timeScale().setVisibleLogicalRange(range);
        });
      } finally {
        tvState.syncingRange = false;
      }
      redrawCanvas();
    };
    mainChart.timeScale().subscribeVisibleLogicalRangeChange((r) => syncRange(mainChart, r));
    tvState.oscCharts.forEach((oc, idx) => {
      oc.timeScale().subscribeVisibleLogicalRangeChange((r) => syncRange(oc, r));
      oc.subscribeCrosshairMove((param) => {
        const ro = oscReadouts[idx];
        if (!ro) return;
        const el = document.getElementById(`tvpVal_${ro.uid}`);
        if (!el) return;
        if (!param || !param.time) el.textContent = ro.lastText;
        else {
          const txt = ro.read(param);
          if (txt != null) el.textContent = txt;
        }
      });
    });

    mainChart.timeScale().fitContent();
    setTimeout(redrawCanvas, 80);
  }

  // =========================================================================
  // RIGHT INSPECTOR DOCK PANELS
  // =========================================================================
  function renderDockPanels(d) {
    const newsEl = document.getElementById("tvpDockNews");
    if (newsEl) {
      const newsHtml = (d.news || []).length
        ? d.news
            .map((n) => {
              const sCls = n.sentiment === "Supportive" ? "text-emerald" : n.sentiment === "Cautious" ? "text-rose" : "muted";
              return `
                <div class="macro-news-chip">
                  <div style="display:flex;justify-content:space-between;font-size:10px;margin-bottom:3px;">
                    <strong style="color:#64d2ff;">${n.topic || "News"} · ${n.published || ""}</strong>
                    <span class="${sCls}">${n.sentiment || "Neutral"}</span>
                  </div>
                  <a href="${n.link || "#"}" target="_blank" style="color:#f1f5f9;text-decoration:none;display:block;line-height:1.38;">${n.title}</a>
                </div>`;
            })
            .join("")
        : `<div class="muted" style="font-size:12px;">No recent headlines returned for ${d.symbol}.</div>`;

      const pe = (d.financials?.past_earnings || []).slice(0, 6);
      const earnHtml = pe.length
        ? pe
            .map((e) => {
              const b = e.reported_eps != null && e.eps_estimate != null ? e.reported_eps >= e.eps_estimate : null;
              return `
                <div class="journal-pro-row">
                  <span class="mono" style="font-size:11px;">${e.date}</span>
                  <span>Est ${e.eps_estimate ?? "—"} / Act <strong>${e.reported_eps ?? "Pend"}</strong></span>
                  <span class="${b === true ? "text-emerald" : b === false ? "text-rose" : "muted"} mono">${e.surprise_pct != null ? `${e.surprise_pct > 0 ? "+" : ""}${e.surprise_pct}%` : "Soon"}</span>
                </div>`;
            })
            .join("")
        : `<div class="muted" style="font-size:11.5px;">No quarterly EPS schedule found.</div>`;

      newsEl.innerHTML = `
        <div style="font-size:11px;font-weight:700;color:#64d2ff;text-transform:uppercase;">Earnings Timeline (${d.symbol})</div>
        ${earnHtml}
        <div style="font-size:11px;font-weight:700;color:#64d2ff;text-transform:uppercase;margin-top:8px;">Live Company News</div>
        ${newsHtml}`;
    }

    const watchEl = document.getElementById("tvpDockWatch");
    if (watchEl) {
      const baseList = ["SPY", "QQQ", "NVDA", "AAPL", "AVGO", "MSFT", "META", "AMZN", "GOOGL", "TSLA", "AMD"];
      const livePass = (window.state?.stocks || [])
        .filter((s) => s.strategy_status === "PASS" || s.ignition_status === "IGNITION")
        .slice(0, 6)
        .map((s) => s.ticker);
      const combined = Array.from(new Set([d.symbol, ...livePass, ...baseList]));
      watchEl.innerHTML = combined
        .map((sym) => {
          const match = (window.state?.stocks || []).find((x) => x.ticker === sym);
          const tag = match?.ignition_status === "IGNITION" ? "IGNITION" : match?.strategy_status === "PASS" ? "PASS" : "LIVE";
          return `
            <div class="tvp-watch-item ${sym === d.symbol ? "active" : ""}" data-wsym="${sym}">
              <div>
                <strong style="color:#fff;">${sym}</strong>
                <span class="muted" style="font-size:10.5px;margin-left:5px;">${match?.earnings_date ? `E ${match.earnings_date.slice(5)}` : "Chart"}</span>
              </div>
              <span class="badge ${tag === "IGNITION" ? "badge-watch" : tag === "PASS" ? "badge-pass" : "badge-tbd"}">${tag}</span>
            </div>`;
        })
        .join("");
      watchEl.querySelectorAll(".tvp-watch-item").forEach((el) => {
        el.addEventListener("click", () => loadTvTerminalSymbol(el.dataset.wsym, tvState.timeframe));
      });
    }

    const finEl = document.getElementById("tvpDockFin");
    if (finEl) {
      const f = d.financials || {};
      finEl.innerHTML = `
        <div class="why-taken-inline"><strong>Financial Statement Health (${f.fin_score ?? "—"}/100):</strong><br>${f.fin_opinion || "Statement metrics loading"}</div>
        <div class="t5k-ledger-row"><span>Revenue Growth YoY</span><strong>${f.revenue_growth != null ? `${f.revenue_growth}%` : "—"}</strong></div>
        <div class="t5k-ledger-row"><span>Gross / Op Margin</span><strong>${f.gross_margin ?? "—"}% / ${f.operating_margin ?? "—"}%</strong></div>
        <div class="t5k-ledger-row"><span>Beat Rate</span><strong>${f.beat_rate_pct != null ? `${f.beat_rate_pct}%` : "—"}</strong></div>
        <div class="t5k-ledger-row"><span>2–3d Pre-Earn Vol</span><strong>${f.vol_2d_vs_prior3d ?? "—"}x ${f.up_vol_surge ? "(Up Surge)" : ""}</strong></div>
        <div class="t5k-ledger-row"><span>Short Float %</span><strong>${f.short_float != null ? `${f.short_float}%` : "—"}</strong></div>
        <div class="t5k-ledger-row"><span>Trailing / Fwd P/E</span><strong>${f.pe_ratio ?? "—"} / ${f.forward_pe ?? "—"}</strong></div>`;
    }
  }

  async function loadTvTerminalSymbol(symOverride = null, tfOverride = null) {
    const sym = (symOverride || document.getElementById("tvpSymInput")?.value || tvState.symbol || "AAPL").trim().toUpperCase();
    const tf = tfOverride || tvState.timeframe || "1d";
    const symChanged = sym !== tvState.symbol;
    tvState.symbol = sym;
    tvState.timeframe = tf;
    if (symChanged) {
      tvState.drawings = loadSymbolDrawings(sym);
      tvState.selectedDrawIdx = -1;
    } else if (!tvState.drawings.length) {
      tvState.drawings = loadSymbolDrawings(sym);
    }

    if (document.getElementById("tvpSymInput")) document.getElementById("tvpSymInput").value = sym;
    document.querySelectorAll("#tvpTimeframePills .pill").forEach((p) => {
      p.classList.toggle("active", p.dataset.tvptf === tf);
    });
    document.getElementById("tvpHeadTicker").textContent = sym;
    document.getElementById("tvpLegOhlc").textContent = `Loading ${sym} (${tf.toUpperCase()})...`;

    try {
      const d = await apiFetch(`/api/terminal/chart?symbol=${encodeURIComponent(sym)}&timeframe=${encodeURIComponent(tf)}`);
      tvState.data = d;
      document.getElementById("tvpHeadTicker").textContent = `${d.symbol} (${d.exchange})`;
      document.getElementById("tvpHeadPrice").textContent = `$${Number(d.live_price).toFixed(2)}`;
      const cCls = d.change >= 0 ? "text-emerald" : "text-rose";
      const chgEl = document.getElementById("tvpHeadChg");
      chgEl.className = `mono ${cCls}`;
      chgEl.textContent = `${d.change >= 0 ? "+" : ""}${d.change.toFixed(2)} (${d.change_pct >= 0 ? "+" : ""}${d.change_pct.toFixed(2)}%)`;
      document.getElementById("tvpHeadVol").textContent = `Vol ${(d.latest_volume / 1e6).toFixed(2)}M`;

      const s3 = d.suggested_3to1 || {};
      document.getElementById("tvpOrdEntry").value = Number(s3.entry || d.live_price).toFixed(2);
      if (tvState.side === "SHORT") {
        const risk = Math.max(0.05, Number(s3.entry || d.live_price) - Number(s3.stop_loss || d.live_price * 0.96));
        document.getElementById("tvpOrdSl").value = (Number(d.live_price) + risk).toFixed(2);
        document.getElementById("tvpOrdTp").value = Math.max(0.01, Number(d.live_price) - 3 * risk).toFixed(2);
      } else {
        document.getElementById("tvpOrdSl").value = Number(s3.stop_loss).toFixed(2);
        document.getElementById("tvpOrdTp").value = Number(s3.take_profit).toFixed(2);
      }
      updateOrderPreview();
      // Refresh comparison symbols if any
      if (tvState.compareList.length) {
        await Promise.all(tvState.compareList.map(async (c) => {
          try {
            const cd = await apiFetch(`/api/terminal/chart?symbol=${encodeURIComponent(c.symbol)}&timeframe=${encodeURIComponent(tf)}`);
            c.candles = cd.candles || [];
          } catch (_) {}
        }));
      }
      syncBottomScaleButtons();
      checkAlertsOnData(d);
      renderTerminalCharts();
      renderDockPanels(d);
      if (tvState.layoutMode !== "1x1") renderSplitPanes();
    } catch (err) {
      document.getElementById("tvpLegOhlc").textContent = `Error: ${err.message}`;
    }
  }

  function applyQuickRange(rangeKey) {
    if (!tvState.mainChart || !tvState.data?.candles?.length) return;
    const candles = tvState.data.candles;
    const total = candles.length;
    document.querySelectorAll("#tvpRangePills .tvp-range-btn").forEach((b) => b.classList.toggle("active", b.dataset.tvprange === rangeKey));
    if (rangeKey === "ALL") {
      tvState.mainChart.timeScale().fitContent();
      return;
    }
    let barsBack = total;
    if (rangeKey === "5D") barsBack = tvState.data.is_intraday ? Math.min(total, 140) : 5;
    else if (rangeKey === "1M") barsBack = tvState.data.is_intraday ? Math.min(total, 380) : 22;
    else if (rangeKey === "3M") barsBack = 63;
    else if (rangeKey === "6M") barsBack = 126;
    else if (rangeKey === "1Y") barsBack = 252;
    else if (rangeKey === "YTD") {
      const yr = new Date().getUTCFullYear().toString();
      const idx = candles.findIndex((c) => String(c.time).startsWith(yr));
      barsBack = idx >= 0 ? total - idx : 180;
    }
    const from = Math.max(0, total - barsBack);
    tvState.mainChart.timeScale().setVisibleLogicalRange({ from, to: total - 1 });
  }

  window.initTvChartTerminal = function () {
    if (!tvState.initialized) {
      tvState.initialized = true;
      bindCanvasInteractions();
      updateIndicatorCountBadge();

      // Swatches in Drawing Style bar
      const dSwBox = document.getElementById("tvpDrawSwatches");
      if (dSwBox && window.TVIndicators) {
        dSwBox.innerHTML = window.TVIndicators.SWATCHES.slice(0, 7)
          .map((c) => `<button type="button" class="tvp-swatch-btn" data-dsw="${c}" style="background:${c};"></button>`)
          .join("");
        dSwBox.querySelectorAll("button[data-dsw]").forEach((b) => {
          b.addEventListener("click", () => {
            document.getElementById("tvpDrawColor").value = b.dataset.dsw;
            document.getElementById("tvpDrawColor").dispatchEvent(new Event("input"));
          });
        });
      }

      document.getElementById("btnTvpLoad").addEventListener("click", () => loadTvTerminalSymbol());
      document.getElementById("tvpSymInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") loadTvTerminalSymbol();
      });
      document.querySelectorAll("#tvpTimeframePills .pill").forEach((p) => {
        p.addEventListener("click", () => loadTvTerminalSymbol(tvState.symbol, p.dataset.tvptf));
      });
      document.getElementById("tvpStyleSelect").addEventListener("change", (e) => {
        tvState.style = e.target.value;
        renderTerminalCharts();
      });

      // Indicators Popover
      document.getElementById("btnTvpIndicators").addEventListener("click", () => {
        const menu = document.getElementById("tvpIndMenu");
        const opening = menu.classList.contains("hidden");
        menu.classList.toggle("hidden");
        if (opening) renderIndicatorsPopover();
      });
      document.getElementById("btnCloseTvpInd").addEventListener("click", () => document.getElementById("tvpIndMenu").classList.add("hidden"));
      document.getElementById("tvpIndSearch").addEventListener("input", renderIndicatorsPopover);
      document.getElementById("btnTvpResetInds").addEventListener("click", () => {
        tvState.activeIndicators = makeDefaultIndicators();
        persistIndicators();
        renderIndicatorsPopover();
        renderTerminalCharts();
      });

      // Indicator Inputs & Style Modal controls
      document.querySelectorAll("#tvpIndModalTabs .tvp-modal-tab").forEach((t) => {
        t.addEventListener("click", () => {
          tvState.editingIndTab = t.dataset.indtab;
          renderIndModalBody();
        });
      });
      const closeIndModal = () => document.getElementById("tvpIndSettingsModal").classList.add("hidden");
      document.getElementById("btnCloseTvpIndModal").addEventListener("click", closeIndModal);
      document.getElementById("btnCancelTvpIndModal").addEventListener("click", closeIndModal);
      document.getElementById("btnResetTvpIndOne").addEventListener("click", () => {
        const d = tvState.editingIndDraft;
        const def = d ? window.TVIndicators?.CATALOG?.[d.type] : null;
        if (d && def) {
          d.params = { ...def.defaultParams };
          d.style = { ...def.defaultStyle };
          renderIndModalBody();
        }
      });
      document.getElementById("btnSaveTvpIndModal").addEventListener("click", () => {
        const idx = tvState.activeIndicators.findIndex((i) => i.uid === tvState.editingIndUid);
        if (idx >= 0 && tvState.editingIndDraft) {
          tvState.activeIndicators[idx] = tvState.editingIndDraft;
          persistIndicators();
          renderTerminalCharts();
          renderIndicatorsPopover();
        }
        closeIndModal();
      });

      // Compare Symbol Popover
      document.getElementById("btnTvpCompare").addEventListener("click", () => {
        document.getElementById("tvpComparePopover").classList.toggle("hidden");
      });
      document.getElementById("btnCloseCompare").addEventListener("click", () => document.getElementById("tvpComparePopover").classList.add("hidden"));
      document.getElementById("btnTvpAddCompare").addEventListener("click", async () => {
        const sym = (document.getElementById("tvpCompareInput").value || "").trim().toUpperCase();
        const color = document.getElementById("tvpCompareColor").value || "#ffd60a";
        if (!sym || sym === tvState.symbol) return;
        try {
          const cd = await apiFetch(`/api/terminal/chart?symbol=${encodeURIComponent(sym)}&timeframe=${encodeURIComponent(tvState.timeframe)}`);
          tvState.compareList = [...tvState.compareList.filter((x) => x.symbol !== sym), { symbol: sym, color, candles: cd.candles || [] }];
          syncBottomScaleButtons();
          renderTerminalCharts();
          document.getElementById("tvpComparePopover").classList.add("hidden");
        } catch (err) {
          if (typeof showToast === "function") showToast(`Compare failed: ${err.message}`);
        }
      });

      // Chart Settings Modal
      document.getElementById("btnTvpChartSettings").addEventListener("click", () => {
        renderChartSettingsModalBody();
        document.getElementById("tvpChartSettingsModal").classList.remove("hidden");
      });
      document.querySelectorAll("#tvpChartModalTabs .tvp-modal-tab").forEach((t) => {
        t.addEventListener("click", () => {
          tvState.chartModalTab = t.dataset.cmtab;
          renderChartSettingsModalBody();
        });
      });
      const closeChartModal = () => document.getElementById("tvpChartSettingsModal").classList.add("hidden");
      document.getElementById("btnCloseTvpChartModal").addEventListener("click", closeChartModal);
      document.getElementById("btnCancelTvpChartModal").addEventListener("click", closeChartModal);
      document.getElementById("btnSaveTvpChartModal").addEventListener("click", closeChartModal);
      document.getElementById("btnResetTvpChartSettings").addEventListener("click", () => {
        tvState.chartSettings = { ...DEFAULT_CHART_SETTINGS };
        persistChartSettings();
        syncBottomScaleButtons();
        renderChartSettingsModalBody();
        renderTerminalCharts();
      });

      // Snapshot PNG & Fullscreen
      document.getElementById("btnTvpSnapshot").addEventListener("click", () => {
        if (!tvState.mainChart) return;
        try {
          const chartCanvas = tvState.mainChart.takeScreenshot();
          const drawCanvas = document.getElementById("tvpDrawCanvas");
          const out = document.createElement("canvas");
          out.width = chartCanvas.width;
          out.height = chartCanvas.height;
          const ctx = out.getContext("2d");
          ctx.drawImage(chartCanvas, 0, 0);
          if (drawCanvas && tvState.showDrawings) ctx.drawImage(drawCanvas, 0, 0, out.width, out.height);
          const a = document.createElement("a");
          a.download = `${tvState.symbol}_${tvState.timeframe}_chart.png`;
          a.href = out.toDataURL("image/png");
          a.click();
        } catch (e) {
          if (typeof showToast === "function") showToast("Snapshot ready inside browser.");
        }
      });
      const applyTerminalResize = (refit = false) => {
        const c = document.getElementById("tvpMainChart");
        const wEl = document.getElementById("tvpMainWrap");
        if (tvState.mainChart && c && c.clientWidth > 0) {
          const newH = Math.max(280, wEl?.clientHeight || 430);
          tvState.mainChart.applyOptions({ width: c.clientWidth, height: newH });
          tvState.oscCharts.forEach((oc, idx) => {
            const box = document.getElementById("tvpOscContainer")?.children?.[idx];
            if (box) oc.applyOptions({ width: box.clientWidth || c.clientWidth });
          });
          if (refit) tvState.mainChart.timeScale().fitContent();
          setTimeout(redrawCanvas, 30);
        }
      };

      const setFullscreenState = (on) => {
        const shell = document.getElementById("tvpShell");
        const btn = document.getElementById("btnTvpFullscreen");
        if (!shell) return;
        shell.classList.toggle("fullscreen-mode", on);
        if (btn) {
          btn.classList.toggle("active", on);
          btn.innerHTML = on ? "✕ Exit Full" : "⛶ Big Chart";
        }
        setTimeout(() => applyTerminalResize(true), 60);
      };

      document.getElementById("btnTvpToggleDock")?.addEventListener("click", (e) => {
        const shell = document.getElementById("tvpShell");
        if (!shell) return;
        const hiddenDock = shell.classList.toggle("hide-dock");
        e.currentTarget.classList.toggle("active", !hiddenDock);
        setTimeout(() => applyTerminalResize(true), 60);
      });

      document.getElementById("btnTvpFullscreen").addEventListener("click", () => {
        const shell = document.getElementById("tvpShell");
        if (!shell) return;
        setFullscreenState(!shell.classList.contains("fullscreen-mode"));
      });

      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          const anyModalOpen = Array.from(document.querySelectorAll(".modal-backdrop")).some((m) => !m.classList.contains("hidden"));
          const shell = document.getElementById("tvpShell");
          if (!anyModalOpen && shell?.classList.contains("fullscreen-mode")) {
            setFullscreenState(false);
          }
        }
      });

      document.getElementById("btnTvpToggleEarnings").addEventListener("click", (e) => {
        tvState.showEarnings = !tvState.showEarnings;
        e.currentTarget.classList.toggle("active", tvState.showEarnings);
        renderTerminalCharts();
      });

      document.getElementById("btnTvpPlotTrades")?.addEventListener("click", async (e) => {
        tvState.showTrades = !tvState.showTrades;
        e.currentTarget.classList.toggle("active", tvState.showTrades);
        if (tvState.showTrades && !tvState.journalTradesCache.length) {
          try {
            const jj = await apiFetch("/api/joint-journal");
            tvState.journalTradesCache = jj.trades || [];
          } catch (_) {}
        }
        renderTerminalCharts();
      });

      // Bar Replay Mode
      const stopReplayPlay = () => {
        tvState.replay.playing = false;
        if (tvState.replay.timer) {
          clearInterval(tvState.replay.timer);
          tvState.replay.timer = null;
        }
        const pb = document.getElementById("btnReplayPlay");
        if (pb) pb.textContent = "▶ Play";
      };
      window.updateReplayUi = function () {
        const lbl = document.getElementById("tvpReplayDateLbl");
        if (!lbl || !tvState.data?.candles?.length) return;
        const bar = tvState.data.candles[tvState.replay.idx];
        lbl.textContent = bar ? `Bar ${tvState.replay.idx + 1}/${tvState.data.candles.length} (${typeof bar.time === "number" ? new Date(bar.time * 1000).toISOString().slice(0, 16).replace("T", " ") : bar.time})` : "Select start bar...";
      };
      document.getElementById("btnTvpReplay")?.addEventListener("click", (e) => {
        const bar = document.getElementById("tvpReplayBar");
        const active = !tvState.replay.active;
        tvState.replay.active = active;
        e.currentTarget.classList.toggle("active", active);
        bar?.classList.toggle("hidden", !active);
        if (active && tvState.data?.candles?.length) {
          tvState.replay.idx = Math.max(20, Math.floor(tvState.data.candles.length * 0.65));
          updateReplayUi();
          renderTerminalCharts();
        } else {
          stopReplayPlay();
          tvState.replay.pickMode = false;
          renderTerminalCharts();
        }
      });
      document.getElementById("btnReplayPick")?.addEventListener("click", () => {
        if (!tvState.replay.active) return;
        stopReplayPlay();
        tvState.replay.pickMode = true;
        document.getElementById("tvpDrawCanvas")?.classList.add("drawing-active");
        const st = document.getElementById("tvpDrawStatus");
        if (st) {
          st.textContent = "Bar Replay: Click any candle to rewind chart to that date";
          st.classList.remove("hidden");
        }
      });
      document.getElementById("btnReplayStepFwd")?.addEventListener("click", () => {
        if (!tvState.data?.candles?.length) return;
        tvState.replay.idx = Math.min(tvState.data.candles.length - 1, tvState.replay.idx + 1);
        updateReplayUi();
        renderTerminalCharts();
      });
      document.getElementById("btnReplayStepBack")?.addEventListener("click", () => {
        if (!tvState.data?.candles?.length) return;
        tvState.replay.idx = Math.max(15, tvState.replay.idx - 1);
        updateReplayUi();
        renderTerminalCharts();
      });
      document.getElementById("btnReplayPlay")?.addEventListener("click", (e) => {
        if (tvState.replay.playing) {
          stopReplayPlay();
          return;
        }
        tvState.replay.playing = true;
        e.currentTarget.textContent = "⏸ Pause";
        const spd = parseInt(document.getElementById("tvpReplaySpeed")?.value || 450, 10) || 450;
        tvState.replay.timer = setInterval(() => {
          if (!tvState.data?.candles?.length || tvState.replay.idx >= tvState.data.candles.length - 1) {
            stopReplayPlay();
            return;
          }
          tvState.replay.idx += 1;
          updateReplayUi();
          renderTerminalCharts();
        }, spd);
      });
      document.getElementById("btnReplayExit")?.addEventListener("click", () => {
        stopReplayPlay();
        tvState.replay.active = false;
        tvState.replay.pickMode = false;
        document.getElementById("tvpReplayBar")?.classList.add("hidden");
        document.getElementById("btnTvpReplay")?.classList.remove("active");
        renderTerminalCharts();
      });

      // Price & RSI Alerts Popover
      function renderAlertsList() {
        const box = document.getElementById("tvpAlertsList");
        if (!box) return;
        const symAlerts = tvState.alerts.filter((a) => a.symbol === tvState.symbol);
        if (!symAlerts.length) {
          box.innerHTML = `<div class="muted" style="font-size:11.5px;">No alerts set for ${tvState.symbol}.</div>`;
          return;
        }
        box.innerHTML = symAlerts
          .map((a) => `
            <div class="tvp-active-ind-row">
              <div>
                <strong style="color:${a.triggered ? "#30d158" : "#ffd60a"};">${a.cond} ${a.value}</strong>
                <span class="muted" style="font-size:10.5px;margin-left:6px;">${a.triggered ? "TRIGGERED ✓" : "Watching"}</span>
              </div>
              <button type="button" class="tvp-leg-btn del" data-delalert="${a.id}">✕</button>
            </div>`)
          .join("");
        box.querySelectorAll("button[data-delalert]").forEach((b) => {
          b.addEventListener("click", () => {
            tvState.alerts = tvState.alerts.filter((x) => x.id !== b.dataset.delalert);
            saveStoredJson(LS_ALERTS_KEY, tvState.alerts);
            renderAlertsList();
            renderTerminalCharts();
          });
        });
      }
      window.drawAlertLinesOnChart = function () {
        if (!tvState.priceSeries) return;
        tvState.alertLines.forEach((al) => { try { tvState.priceSeries.removePriceLine(al); } catch (_) {} });
        tvState.alertLines = [];
        tvState.alerts
          .filter((a) => a.symbol === tvState.symbol && (a.cond === "ABOVE" || a.cond === "BELOW"))
          .forEach((a) => {
            tvState.alertLines.push(
              tvState.priceSeries.createPriceLine({
                price: Number(a.value),
                color: a.triggered ? "#30d158" : "#ffd60a",
                lineWidth: 1,
                lineStyle: window.LightweightCharts.LineStyle.Dotted,
                axisLabelVisible: true,
                title: `🔔 ${a.cond}`,
              })
            );
          });
      };
      window.checkAlertsOnData = function (d) {
        if (!d || !d.candles?.length) return;
        const px = Number(d.live_price);
        const rsiPts = window.TVIndicators?.computeSeries("rsi", { length: 14 }, d.candles)?.main || [];
        const curRsi = rsiPts.length ? rsiPts[rsiPts.length - 1].value : null;
        let changed = false;
        tvState.alerts.forEach((a) => {
          if (a.symbol !== d.symbol || a.triggered) return;
          const hit =
            (a.cond === "ABOVE" && px >= Number(a.value)) ||
            (a.cond === "BELOW" && px <= Number(a.value)) ||
            (a.cond === "RSI_LT" && curRsi != null && curRsi <= Number(a.value)) ||
            (a.cond === "RSI_GT" && curRsi != null && curRsi >= Number(a.value));
          if (hit) {
            a.triggered = true;
            changed = true;
            const msg = `Alert Hit: ${d.symbol} ${a.cond} ${a.value} (Live $${px.toFixed(2)})`;
            if (typeof showToast === "function") showToast(msg);
            if (window.Notification && Notification.permission === "granted") {
              new Notification("EarningsEdge Chart Alert", { body: msg });
            }
          }
        });
        if (changed) saveStoredJson(LS_ALERTS_KEY, tvState.alerts);
      };
      document.getElementById("btnTvpAlerts")?.addEventListener("click", () => {
        const pop = document.getElementById("tvpAlertsPopover");
        const opening = pop?.classList.contains("hidden");
        pop?.classList.toggle("hidden");
        if (opening) {
          document.getElementById("tvpAlertVal").value = tvState.data?.live_price ? Number(tvState.data.live_price).toFixed(2) : "";
          renderAlertsList();
        }
      });
      document.getElementById("btnCloseTvpAlerts")?.addEventListener("click", () => document.getElementById("tvpAlertsPopover")?.classList.add("hidden"));
      document.getElementById("btnAddTvpAlert")?.addEventListener("click", () => {
        const cond = document.getElementById("tvpAlertCond").value;
        const val = parseFloat(document.getElementById("tvpAlertVal").value);
        if (!Number.isFinite(val)) return;
        if (window.Notification && Notification.permission === "default") {
          Notification.requestPermission().catch(() => {});
        }
        tvState.alerts.push({ id: `al_${Date.now()}`, symbol: tvState.symbol, cond, value: val, triggered: false });
        saveStoredJson(LS_ALERTS_KEY, tvState.alerts);
        renderAlertsList();
        drawAlertLinesOnChart();
      });

      // Multi-Chart Split View (1x1 Single, 2-Pane Split, 4-Grid Sync)
      window.renderSplitPanes = async function () {
        const grid = document.getElementById("tvpSplitGrid");
        if (!grid) return;
        tvState.splitCharts.forEach((c) => { try { c.remove(); } catch (_) {} });
        tvState.splitCharts = [];
        grid.innerHTML = "";
        if (tvState.layoutMode === "1x1") {
          grid.classList.add("hidden");
          return;
        }
        grid.classList.remove("hidden");
        const count = tvState.layoutMode === "2h" ? 1 : 3;
        grid.style.gridTemplateColumns = count === 1 ? "1fr" : "repeat(3, minmax(0, 1fr))";
        for (let idx = 0; idx < count; idx++) {
          const cfg = tvState.splitConfigs[idx] || { symbol: "SPY", timeframe: "1d" };
          const pane = document.createElement("div");
          pane.className = "tvp-split-pane";
          pane.innerHTML = `
            <div class="tvp-split-head">
              <div style="display:flex;align-items:center;gap:5px;">
                <input class="ctrl-input mono" value="${cfg.symbol}" data-spsym="${idx}" style="width:74px;padding:2px 6px;font-size:11px;text-transform:uppercase;" />
                <select class="ctrl-select" data-sptf="${idx}" style="height:24px;padding:1px 4px;font-size:11px;">
                  ${["5m", "15m", "1h", "4h", "1d", "1w"].map((tf) => `<option value="${tf}" ${cfg.timeframe === tf ? "selected" : ""}>${tf}</option>`).join("")}
                </select>
              </div>
              <span class="mono muted" style="font-size:11px;" id="tvpSpPx_${idx}">Loading...</span>
            </div>
            <div class="tvp-split-chart" id="tvpSpBox_${idx}"></div>`;
          grid.appendChild(pane);

          const symInp = pane.querySelector(`[data-spsym="${idx}"]`);
          const tfSel = pane.querySelector(`[data-sptf="${idx}"]`);
          const loadSub = async () => {
            const s = (symInp.value || "SPY").trim().toUpperCase();
            const tf = tfSel.value || "1d";
            tvState.splitConfigs[idx] = { symbol: s, timeframe: tf };
            try {
              const subD = await apiFetch(`/api/terminal/chart?symbol=${encodeURIComponent(s)}&timeframe=${encodeURIComponent(tf)}`);
              const pxEl = document.getElementById(`tvpSpPx_${idx}`);
              if (pxEl) pxEl.textContent = `$${Number(subD.live_price).toFixed(2)} (${subD.change_pct >= 0 ? "+" : ""}${subD.change_pct}%)`;
              const box = document.getElementById(`tvpSpBox_${idx}`);
              if (!box || !window.LightweightCharts) return;
              box.innerHTML = "";
              const sc = window.LightweightCharts.createChart(box, {
                width: box.clientWidth || 320,
                height: 210,
                layout: { attributionLogo: false, background: { color: tvState.chartSettings.bgColor }, textColor: tvState.chartSettings.textColor },
                grid: { vertLines: { color: "rgba(148,163,184,0.06)" }, horzLines: { color: "rgba(148,163,184,0.06)" } },
                timeScale: { timeVisible: subD.is_intraday },
              });
              const cs = sc.addCandlestickSeries({ upColor: tvState.chartSettings.upColor, downColor: tvState.chartSettings.downColor, borderVisible: false });
              cs.setData(subD.candles || []);
              sc.timeScale().fitContent();
              tvState.splitCharts.push(sc);
            } catch (_) {}
          };
          symInp.addEventListener("keydown", (e) => { if (e.key === "Enter") loadSub(); });
          tfSel.addEventListener("change", loadSub);
          loadSub();
        }
      };
      document.getElementById("tvpLayoutSelect")?.addEventListener("change", (e) => {
        tvState.layoutMode = e.target.value || "1x1";
        renderSplitPanes();
      });
      document.getElementById("btnTvpPlotPlan").addEventListener("click", (e) => {
        tvState.showPlanLines = !tvState.showPlanLines;
        e.currentTarget.classList.toggle("active", tvState.showPlanLines);
        if (tvState.showPlanLines) drawPlanLinesOnChart();
        else clearPlanLines();
      });

      // Drawing tools & style controls
      document.querySelectorAll("#tvpDrawingTools .tvp-tool-btn[data-tool]").forEach((b) => {
        b.addEventListener("click", () => setDrawingTool(b.dataset.tool));
      });
      document.getElementById("btnTvpMagnet").addEventListener("click", (e) => {
        tvState.drawStyle.magnet = !tvState.drawStyle.magnet;
        e.currentTarget.classList.toggle("active", tvState.drawStyle.magnet);
      });
      document.getElementById("btnTvpToggleDraws").addEventListener("click", (e) => {
        tvState.showDrawings = !tvState.showDrawings;
        e.currentTarget.classList.toggle("active", tvState.showDrawings);
        redrawCanvas();
      });
      document.getElementById("btnTvpUndoDraw").addEventListener("click", () => {
        if (!tvState.drawings.length) return;
        const popped = tvState.drawings.pop();
        if (popped) tvState.redoStack.push(popped);
        tvState.selectedDrawIdx = -1;
        persistDrawings();
        syncDrawPropsBar();
        redrawCanvas();
      });
      document.getElementById("btnTvpRedoDraw")?.addEventListener("click", () => {
        if (!tvState.redoStack.length) return;
        const restored = tvState.redoStack.pop();
        if (restored) tvState.drawings.push(restored);
        persistDrawings();
        syncDrawPropsBar();
        redrawCanvas();
      });
      document.addEventListener("keydown", (e) => {
        if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "z" && document.getElementById("tab-tvchart")?.classList.contains("active")) {
          const activeEl = document.activeElement?.tagName;
          if (activeEl === "INPUT" || activeEl === "TEXTAREA") return;
          e.preventDefault();
          if (e.shiftKey) document.getElementById("btnTvpRedoDraw")?.click();
          else document.getElementById("btnTvpUndoDraw")?.click();
        }
      });
      document.getElementById("btnTvpClearDraw").addEventListener("click", () => {
        tvState.redoStack = [];
        tvState.drawings = [];
        tvState.pendingPt = null;
        tvState.selectedDrawIdx = -1;
        persistDrawings();
        syncDrawPropsBar();
        redrawCanvas();
      });

      document.getElementById("tvpDrawColor").addEventListener("input", (e) => {
        tvState.drawStyle.color = e.target.value;
        if (tvState.selectedDrawIdx >= 0 && tvState.drawings[tvState.selectedDrawIdx]) {
          tvState.drawings[tvState.selectedDrawIdx].color = e.target.value;
          persistDrawings();
          redrawCanvas();
        }
      });
      document.getElementById("tvpDrawWidth").addEventListener("change", (e) => {
        tvState.drawStyle.lineWidth = parseInt(e.target.value, 10) || 2;
        if (tvState.selectedDrawIdx >= 0 && tvState.drawings[tvState.selectedDrawIdx]) {
          tvState.drawings[tvState.selectedDrawIdx].lineWidth = tvState.drawStyle.lineWidth;
          persistDrawings();
          redrawCanvas();
        }
      });
      document.getElementById("tvpDrawLineStyle").addEventListener("change", (e) => {
        tvState.drawStyle.lineStyle = e.target.value;
        if (tvState.selectedDrawIdx >= 0 && tvState.drawings[tvState.selectedDrawIdx]) {
          tvState.drawings[tvState.selectedDrawIdx].lineStyle = e.target.value;
          persistDrawings();
          redrawCanvas();
        }
      });
      document.getElementById("btnTvpDelSelected").addEventListener("click", () => {
        if (tvState.selectedDrawIdx >= 0) {
          tvState.drawings.splice(tvState.selectedDrawIdx, 1);
          tvState.selectedDrawIdx = -1;
          persistDrawings();
          syncDrawPropsBar();
          redrawCanvas();
        }
      });

      // Inline Text Tool
      const confirmText = () => {
        const txt = (document.getElementById("tvpTextNoteInput").value || "").trim();
        if (txt && tvState.pendingTextPt) {
          tvState.drawings.push({
            type: "text",
            p1: { logical: tvState.pendingTextPt.logical, price: tvState.pendingTextPt.price },
            text: txt,
            color: tvState.drawStyle.color,
            lineWidth: tvState.drawStyle.lineWidth,
          });
          persistDrawings();
          redrawCanvas();
        }
        tvState.pendingTextPt = null;
        document.getElementById("tvpTextBoxOverlay").classList.add("hidden");
      };
      document.getElementById("btnTvpConfirmText").addEventListener("click", confirmText);
      document.getElementById("btnTvpCancelText").addEventListener("click", () => {
        tvState.pendingTextPt = null;
        document.getElementById("tvpTextBoxOverlay").classList.add("hidden");
      });
      document.getElementById("tvpTextNoteInput").addEventListener("keydown", (e) => {
        if (e.key === "Enter") confirmText();
        if (e.key === "Escape") {
          tvState.pendingTextPt = null;
          document.getElementById("tvpTextBoxOverlay").classList.add("hidden");
        }
      });

      // Bottom Range & Scale Strip
      document.querySelectorAll("#tvpRangePills .tvp-range-btn").forEach((b) => {
        b.addEventListener("click", () => applyQuickRange(b.dataset.tvprange));
      });
      document.getElementById("btnTvpScaleLog").addEventListener("click", () => {
        tvState.chartSettings.scaleMode = tvState.chartSettings.scaleMode === 1 ? 0 : 1;
        persistChartSettings();
        syncBottomScaleButtons();
        renderTerminalCharts();
      });
      document.getElementById("btnTvpScalePct").addEventListener("click", () => {
        tvState.chartSettings.scaleMode = tvState.chartSettings.scaleMode === 2 ? 0 : 2;
        persistChartSettings();
        syncBottomScaleButtons();
        renderTerminalCharts();
      });
      document.getElementById("btnTvpScaleAuto").addEventListener("click", () => {
        tvState.chartSettings.autoScale = true;
        if (tvState.mainChart) {
          tvState.mainChart.priceScale("right").applyOptions({ autoScale: true });
          tvState.mainChart.timeScale().fitContent();
        }
        syncBottomScaleButtons();
      });

      // Clock ticker
      const tickClock = () => {
        const el = document.getElementById("tvpClockReadout");
        if (el) {
          el.textContent = new Date().toLocaleTimeString("en-US", { timeZone: "America/New_York", hour12: false }) + " EST";
        }
      };
      tickClock();
      setInterval(tickClock, 1000);

      // Inspector Dock tabs
      document.querySelectorAll("#tvpDockTabs .tvp-dock-tab").forEach((b) => {
        b.addEventListener("click", () => {
          tvState.dockTab = b.dataset.tvpdock;
          document.querySelectorAll("#tvpDockTabs .tvp-dock-tab").forEach((x) => x.classList.toggle("active", x === b));
          document.getElementById("tvpDockTrade").classList.toggle("hidden", tvState.dockTab !== "trade");
          document.getElementById("tvpDockNews").classList.toggle("hidden", tvState.dockTab !== "news");
          document.getElementById("tvpDockWatch").classList.toggle("hidden", tvState.dockTab !== "watch");
          document.getElementById("tvpDockFin").classList.toggle("hidden", tvState.dockTab !== "fin");
        });
      });

      // Order Ticket controls
      const setSide = (s) => {
        tvState.side = s;
        document.getElementById("tvpSideLong").classList.toggle("active", s === "LONG");
        document.getElementById("tvpSideShort").classList.toggle("active", s === "SHORT");
        const e = parseFloat(document.getElementById("tvpOrdEntry").value) || 0;
        const sl = parseFloat(document.getElementById("tvpOrdSl").value) || 0;
        const dist = Math.max(0.05, Math.abs(e - sl) || e * 0.04);
        if (s === "SHORT" && sl <= e) {
          document.getElementById("tvpOrdSl").value = (e + dist).toFixed(2);
        } else if (s === "LONG" && (sl >= e || sl <= 0)) {
          document.getElementById("tvpOrdSl").value = Math.max(0.01, e - dist).toFixed(2);
        }
        document.getElementById("btnTvpAuto3to1").click();
        if (tvState.showPlanLines) drawPlanLinesOnChart();
      };
      document.getElementById("tvpSideLong").addEventListener("click", () => setSide("LONG"));
      document.getElementById("tvpSideShort").addEventListener("click", () => setSide("SHORT"));
      ["tvpOrdEntry", "tvpOrdSl", "tvpOrdTp", "tvpOrdShares"].forEach((id) => {
        document.getElementById(id).addEventListener("input", updateOrderPreview);
      });
      document.getElementById("btnTvpAuto3to1").addEventListener("click", () => {
        const e = parseFloat(document.getElementById("tvpOrdEntry").value) || 0;
        let sl = parseFloat(document.getElementById("tvpOrdSl").value) || 0;
        const fallbackDist = Math.max(0.05, e * 0.04);
        if (tvState.side === "SHORT") {
          if (sl <= e) {
            sl = e + Math.max(0.05, Math.abs(e - sl) || fallbackDist);
            document.getElementById("tvpOrdSl").value = sl.toFixed(2);
          }
          document.getElementById("tvpOrdTp").value = Math.max(0.01, e - 3 * (sl - e)).toFixed(2);
        } else {
          if (sl >= e || sl <= 0) {
            sl = Math.max(0.01, e - Math.max(0.05, Math.abs(e - sl) || fallbackDist));
            document.getElementById("tvpOrdSl").value = sl.toFixed(2);
          }
          document.getElementById("tvpOrdTp").value = (e + 3 * (e - sl)).toFixed(2);
        }
        updateOrderPreview();
        if (tvState.showPlanLines) drawPlanLinesOnChart();
      });
      document.getElementById("btnTvpPreviewLines").addEventListener("click", () => {
        tvState.showPlanLines = true;
        document.getElementById("btnTvpPlotPlan").classList.add("active");
        drawPlanLinesOnChart();
      });
      document.getElementById("btnTvpPlaceOrder").addEventListener("click", async () => {
        const dest = document.getElementById("tvpOrdDest").value;
        const entry = parseFloat(document.getElementById("tvpOrdEntry").value);
        const sl = parseFloat(document.getElementById("tvpOrdSl").value);
        const tp = parseFloat(document.getElementById("tvpOrdTp").value);
        const shares = parseFloat(document.getElementById("tvpOrdShares").value) || 1;
        const btn = document.getElementById("btnTvpPlaceOrder");
        btn.disabled = true;
        btn.textContent = "Placing...";
        try {
          if (dest === "BOT") {
            const res = await apiFetch("/api/test5k/execute", {
              method: "POST",
              body: JSON.stringify({ symbol: tvState.symbol, strategy_name: "AUTO", entry_mode: "market" }),
            });
            if (typeof showToast === "function") showToast(`$10K Bot executed ${tvState.symbol} @ $${res.trade?.entry_price}!`);
          } else {
            await apiFetch("/api/joint-journal/trades", {
              method: "POST",
              body: JSON.stringify({
                symbol: tvState.symbol,
                side: tvState.side,
                strategy_name: "Chart Terminal PRO",
                setup_tag: "Technical Chart Setup",
                execution_grade: "A",
                emotion_tag: "Calm / Planned",
                entry_price: entry,
                stop_loss: sl,
                take_profit: tp,
                shares,
                status: "OPEN",
                notes: `Placed directly inside Chart Terminal PRO (${tvState.timeframe.toUpperCase()})`,
              }),
            });
            if (typeof showToast === "function") showToast(`Logged ${tvState.side} ${tvState.symbol} to Personal Journal!`);
          }
        } catch (err) {
          if (typeof showToast === "function") showToast(`Order failed: ${err.message}`);
        } finally {
          btn.disabled = false;
          btn.textContent = "Place Trade";
        }
      });

      window.addEventListener("resize", () => applyTerminalResize(false));
    }
    loadTvTerminalSymbol(tvState.symbol, tvState.timeframe);
  };
})();
