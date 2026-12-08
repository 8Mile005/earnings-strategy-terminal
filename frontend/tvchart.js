/* Chart Terminal PRO — Unlimited TradingView-Style Workstation (Zero Subscription Fees) */

(function () {
  const tvState = {
    initialized: false,
    symbol: "AAPL",
    timeframe: "1d",
    style: "candles",
    showEarnings: true,
    showPlanLines: false,
    side: "LONG",
    dockTab: "trade",
    tool: "cursor",
    pendingPt: null,
    drawings: [], // { type, p1:{logical, price}, p2?:{logical, price}, price?:number }
    data: null,
    mainChart: null,
    priceSeries: null,
    volSeries: null,
    overlaySeries: {},
    planLines: [],
    oscCharts: [],
    syncingRange: false,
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
    test5k: "Test 10K Monthly Challenge",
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

  function getActiveOverlays() {
    return Array.from(document.querySelectorAll("#tvpOverlayChecks input:checked")).map((i) => i.value);
  }
  function getActiveOscs() {
    return Array.from(document.querySelectorAll("#tvpOscChecks input:checked")).map((i) => i.value);
  }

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
  // INTERACTIVE CANVAS DRAWING ENGINE (Trendline, H-Line, Fib, 3:1 Box, Ruler)
  // =========================================================================
  function getCanvasMetrics(clientX, clientY) {
    const canvas = document.getElementById("tvpDrawCanvas");
    if (!canvas || !tvState.mainChart || !tvState.priceSeries) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    const y = clientY - rect.top;
    const logical = tvState.mainChart.timeScale().coordinateToLogical(x);
    const price = tvState.priceSeries.coordinateToPrice(y);
    if (logical === null || price === null) return null;
    return { logical, price, x, y };
  }

  function toPixel(pt) {
    if (!pt || !tvState.mainChart || !tvState.priceSeries) return null;
    const x = tvState.mainChart.timeScale().logicalToCoordinate(pt.logical);
    const y = tvState.priceSeries.priceToCoordinate(pt.price);
    if (x === null || y === null) return null;
    return { x, y };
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

    if (!tvState.mainChart || !tvState.priceSeries) return;

    tvState.drawings.forEach((d) => {
      if (d.type === "hline") {
        const y = tvState.priceSeries.priceToCoordinate(d.price);
        if (y === null) return;
        ctx.save();
        ctx.strokeStyle = "#ff9f0a";
        ctx.lineWidth = 1.6;
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w - 54, y);
        ctx.stroke();
        ctx.fillStyle = "#ff9f0a";
        ctx.font = "600 10.5px SF Mono, monospace";
        ctx.fillText(`S/R $${d.price.toFixed(2)}`, 10, y - 5);
        ctx.restore();
      } else if (d.type === "trendline") {
        const a = toPixel(d.p1);
        const b = toPixel(d.p2);
        if (!a || !b) return;
        ctx.save();
        ctx.strokeStyle = "#3b9eff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
        ctx.stroke();
        [a, b].forEach((p) => {
          ctx.fillStyle = "#fff";
          ctx.beginPath();
          ctx.arc(p.x, p.y, 4, 0, Math.PI * 2);
          ctx.fill();
        });
        ctx.restore();
      } else if (d.type === "fib") {
        const a = toPixel(d.p1);
        const b = toPixel(d.p2);
        if (!a || !b) return;
        const left = Math.min(a.x, b.x);
        const right = Math.max(a.x, b.x, left + 130);
        const pHigh = Math.max(d.p1.price, d.p2.price);
        const pLow = Math.min(d.p1.price, d.p2.price);
        const span = pHigh - pLow;
        const levels = [
          [0, "#94a3b8"],
          [0.236, "#64d2ff"],
          [0.382, "#30d158"],
          [0.5, "#ff9f0a"],
          [0.618, "#bf5af2"],
          [0.786, "#ff453a"],
          [1, "#94a3b8"],
        ];
        ctx.save();
        levels.forEach(([ratio, col]) => {
          const lvlPx = d.p2.price >= d.p1.price ? pHigh - span * ratio : pLow + span * ratio;
          const y = tvState.priceSeries.priceToCoordinate(lvlPx);
          if (y === null) return;
          ctx.strokeStyle = col;
          ctx.lineWidth = 1.2;
          ctx.beginPath();
          ctx.moveTo(left, y);
          ctx.lineTo(right, y);
          ctx.stroke();
          ctx.fillStyle = col;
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
        const bw = 150;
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
        ctx.fillText(`+3R $${d.tpPrice.toFixed(2)}`, a.x + 6, yTp + 12);
        ctx.fillText(`-1R $${d.slPrice.toFixed(2)}`, a.x + 6, ySl - 5);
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
        ctx.fillRect(b.x + 6, b.y - 20, 155, 22);
        ctx.fillStyle = diff >= 0 ? "#6ee7b7" : "#fda4af";
        ctx.font = "700 10.5px SF Mono, monospace";
        ctx.fillText(`${diff >= 0 ? "+" : ""}${diff.toFixed(2)} (${pct}%) · ${bars}b`, b.x + 11, b.y - 5);
        ctx.restore();
      }
    });
  }

  function setDrawingTool(tool) {
    tvState.tool = tool;
    tvState.pendingPt = null;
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
          hline: "Horizontal S/R: Click any price level to draw line",
          fib: "Fibonacci: Click Swing Low, then Swing High",
          longbox: "3:1 Position Box: Click entry price to draw & sync Trade Ticket",
          ruler: "Price Ruler: Click start bar, then end bar to measure %",
        };
        st.textContent = hints[tool] || "";
        st.classList.remove("hidden");
      }
    }
  }

  function bindCanvasClick() {
    const canvas = document.getElementById("tvpDrawCanvas");
    if (!canvas || canvas.dataset.bound) return;
    canvas.dataset.bound = "1";
    canvas.addEventListener("click", (e) => {
      if (tvState.tool === "cursor") return;
      const pt = getCanvasMetrics(e.clientX, e.clientY);
      if (!pt) return;

      if (tvState.tool === "hline") {
        tvState.drawings.push({ type: "hline", price: pt.price });
        redrawCanvas();
        return;
      }
      if (tvState.tool === "longbox") {
        const atr = tvState.data?.suggested_3to1?.atr14 || pt.price * 0.025;
        const risk = Math.max(pt.price * 0.02, 2.0 * atr);
        const slPrice = Number((pt.price - risk).toFixed(2));
        const tpPrice = Number((pt.price + 3.0 * risk).toFixed(2));
        tvState.drawings.push({ type: "longbox", p1: { logical: pt.logical, price: pt.price }, slPrice, tpPrice });
        document.getElementById("tvpOrdEntry").value = pt.price.toFixed(2);
        document.getElementById("tvpOrdSl").value = slPrice.toFixed(2);
        document.getElementById("tvpOrdTp").value = tpPrice.toFixed(2);
        updateOrderPreview();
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
        });
        tvState.pendingPt = null;
        setDrawingTool(tvState.tool);
        redrawCanvas();
      }
    });
  }

  // =========================================================================
  // RENDER MAIN CHART + UNLIMITED OVERLAYS + SYNCHRONIZED OSCILLATOR PANES
  // =========================================================================
  function destroyCharts() {
    if (tvState.mainChart) {
      try { tvState.mainChart.remove(); } catch (_) {}
      tvState.mainChart = null;
    }
    tvState.priceSeries = null;
    tvState.volSeries = null;
    tvState.overlaySeries = {};
    tvState.planLines = [];
    tvState.oscCharts.forEach((c) => {
      try { c.remove(); } catch (_) {}
    });
    tvState.oscCharts = [];
    const mainEl = document.getElementById("tvpMainChart");
    if (mainEl) mainEl.innerHTML = "";
    const oscEl = document.getElementById("tvpOscContainer");
    if (oscEl) oscEl.innerHTML = "";
  }

  function renderTerminalCharts() {
    const d = tvState.data;
    if (!d || !window.LightweightCharts || !d.candles?.length) return;

    destroyCharts();
    const LWC = window.LightweightCharts;
    const container = document.getElementById("tvpMainChart");
    const activeOvs = getActiveOverlays();
    const activeOscs = getActiveOscs();

    const mainChart = LWC.createChart(container, {
      width: container.clientWidth,
      height: 430,
      layout: { background: { color: "#0a0f1a" }, textColor: "#94a3b8" },
      grid: { vertLines: { color: "rgba(148,163,184,0.06)" }, horzLines: { color: "rgba(148,163,184,0.06)" } },
      crosshair: { mode: LWC.CrosshairMode.Normal },
      rightPriceScale: { borderColor: "rgba(255,255,255,0.1)" },
      timeScale: { borderColor: "rgba(255,255,255,0.1)", timeVisible: d.is_intraday, secondsVisible: false },
    });
    tvState.mainChart = mainChart;

    // Main Price Series according to Chart Style
    let pSeries;
    if (tvState.style === "bars") {
      pSeries = mainChart.addBarSeries({ upColor: "#30d158", downColor: "#ff453a" });
      pSeries.setData(d.candles);
    } else if (tvState.style === "line") {
      pSeries = mainChart.addLineSeries({ color: "#3b9eff", lineWidth: 2 });
      pSeries.setData(d.candles.map((c) => ({ time: c.time, value: c.close })));
    } else if (tvState.style === "area") {
      pSeries = mainChart.addAreaSeries({ lineColor: "#3b9eff", topColor: "rgba(10,132,255,0.34)", bottomColor: "rgba(10,132,255,0.02)", lineWidth: 2 });
      pSeries.setData(d.candles.map((c) => ({ time: c.time, value: c.close })));
    } else if (tvState.style === "hollow") {
      pSeries = mainChart.addCandlestickSeries({
        upColor: "transparent", downColor: "#ff453a",
        borderUpColor: "#30d158", borderDownColor: "#ff453a",
        wickUpColor: "#30d158", wickDownColor: "#ff453a",
      });
      pSeries.setData(d.candles);
    } else {
      pSeries = mainChart.addCandlestickSeries({
        upColor: "#30d158", downColor: "#ff453a",
        borderVisible: false, wickUpColor: "#30d158", wickDownColor: "#ff453a",
      });
      pSeries.setData(d.candles);
    }
    tvState.priceSeries = pSeries;

    if (tvState.showEarnings && d.markers?.length) {
      try { pSeries.setMarkers(d.markers); } catch (_) {}
    }

    // Real Volume + 20 MA Overlay at bottom 18% of main pane
    if (activeOvs.includes("volume") && d.volume?.length) {
      const volS = mainChart.addHistogramSeries({
        priceFormat: { type: "volume" },
        priceScaleId: "vol_scale",
      });
      mainChart.priceScale("vol_scale").applyOptions({ scaleMargins: { top: 0.82, bottom: 0.0 } });
      volS.setData(d.volume);
      tvState.volSeries = volS;
    }

    // Overlay Indicator Series
    const ovDefs = {
      ema9: { color: "#64d2ff", width: 1.3 },
      ema20: { color: "#ff9f0a", width: 1.6 },
      ema50: { color: "#bf5af2", width: 1.6 },
      ema200: { color: "#ffffff", width: 1.8 },
      sma50: { color: "#0a84ff", width: 1.5, style: 2 },
      vwap: { color: "#ffd60a", width: 1.8 },
      supertrend: { color: "#30d158", width: 1.8 },
      psar: { color: "#ff6961", width: 1, style: 3 },
    };
    const ovMap = d.overlays || {};
    Object.entries(ovDefs).forEach(([key, cfg]) => {
      if (activeOvs.includes(key) && ovMap[key]?.length) {
        const s = mainChart.addLineSeries({
          color: cfg.color,
          lineWidth: cfg.width,
          lineStyle: cfg.style || 0,
          priceLineVisible: false,
          lastValueVisible: false,
        });
        s.setData(ovMap[key]);
      }
    });
    if (activeOvs.includes("bb")) {
      [["bb_upper", "#5e5ce6"], ["bb_middle", "rgba(94,92,230,0.6)"], ["bb_lower", "#5e5ce6"]].forEach(([k, col]) => {
        if (ovMap[k]?.length) {
          const s = mainChart.addLineSeries({ color: col, lineWidth: 1.2, priceLineVisible: false, lastValueVisible: false });
          s.setData(ovMap[k]);
        }
      });
    }
    if (activeOvs.includes("ichimoku")) {
      [
        ["ichimoku_tenkan", "#ff453a"],
        ["ichimoku_kijun", "#0a84ff"],
        ["ichimoku_span_a", "rgba(48,209,88,0.65)"],
        ["ichimoku_span_b", "rgba(255,69,58,0.65)"],
      ].forEach(([k, col]) => {
        if (ovMap[k]?.length) {
          const s = mainChart.addLineSeries({ color: col, lineWidth: 1.2, priceLineVisible: false, lastValueVisible: false });
          s.setData(ovMap[k]);
        }
      });
    }

    if (tvState.showPlanLines) drawPlanLinesOnChart();

    // Update Legend dynamically on Crosshair move
    const lastC = d.candles[d.candles.length - 1];
    const lastV = d.volume[d.volume.length - 1];
    const updateLegend = (bar, volVal) => {
      if (!bar) return;
      const pct = bar.open ? (((bar.close - bar.open) / bar.open) * 100).toFixed(2) : "0.00";
      const cls = bar.close >= bar.open ? "text-emerald" : "text-rose";
      const vFmt = volVal != null ? `${(volVal / 1e6).toFixed(2)}M` : "—";
      document.getElementById("tvpLegTitle").textContent = `${d.symbol} · ${d.timeframe.toUpperCase()}`;
      document.getElementById("tvpLegOhlc").innerHTML = `O ${bar.open} H ${bar.high} L ${bar.low} C <span class="${cls}">${bar.close} (${pct >= 0 ? "+" : ""}${pct}%)</span> · Vol ${vFmt}`;
    };
    updateLegend(lastC, lastV?.value);
    document.getElementById("tvpLegInds").textContent =
      [...activeOvs.map((x) => x.toUpperCase()), ...activeOscs.map((x) => x.toUpperCase())].join(" · ") || "Clean Price Action";

    mainChart.subscribeCrosshairMove((param) => {
      if (!param || !param.time) {
        updateLegend(lastC, lastV?.value);
        return;
      }
      const b = param.seriesData.get(pSeries);
      const v = tvState.volSeries ? param.seriesData.get(tvState.volSeries) : null;
      if (b && b.open != null) updateLegend(b, v?.value);
      else if (b && b.value != null) updateLegend({ open: b.value, high: b.value, low: b.value, close: b.value }, v?.value);
    });

    // Build synchronized lower Oscillator Panes
    const oscWrap = document.getElementById("tvpOscContainer");
    const oscData = d.oscillators || {};
    const addOscPane = (title, buildFn) => {
      const box = document.createElement("div");
      box.className = "tvp-osc-pane";
      box.style.height = "125px";
      const lbl = document.createElement("div");
      lbl.className = "tvp-osc-lbl";
      lbl.textContent = title;
      box.appendChild(lbl);
      oscWrap.appendChild(box);
      const ch = LWC.createChart(box, {
        width: box.clientWidth || container.clientWidth,
        height: 125,
        layout: { background: { color: "#0b111e" }, textColor: "#94a3b8" },
        grid: { vertLines: { color: "rgba(148,163,184,0.05)" }, horzLines: { color: "rgba(148,163,184,0.05)" } },
        rightPriceScale: { borderColor: "rgba(255,255,255,0.08)" },
        timeScale: { visible: false },
      });
      buildFn(ch);
      tvState.oscCharts.push(ch);
    };

    if (activeOscs.includes("rsi") && oscData.rsi14?.length) {
      addOscPane("RSI (14)", (ch) => {
        const s = ch.addLineSeries({ color: "#bf5af2", lineWidth: 1.8 });
        s.setData(oscData.rsi14);
        s.createPriceLine({ price: 70, color: "rgba(255,69,58,0.5)", lineStyle: 2, lineWidth: 1 });
        s.createPriceLine({ price: 30, color: "rgba(48,209,88,0.5)", lineStyle: 2, lineWidth: 1 });
      });
    }
    if (activeOscs.includes("macd") && oscData.macd_line?.length) {
      addOscPane("MACD (12, 26, 9)", (ch) => {
        const h = ch.addHistogramSeries({});
        h.setData(oscData.macd_hist);
        const l1 = ch.addLineSeries({ color: "#0a84ff", lineWidth: 1.5 });
        l1.setData(oscData.macd_line);
        const l2 = ch.addLineSeries({ color: "#ff9f0a", lineWidth: 1.5 });
        l2.setData(oscData.macd_signal);
      });
    }
    if (activeOscs.includes("stoch") && oscData.stoch_k?.length) {
      addOscPane("Stochastic (14, 3)", (ch) => {
        const sk = ch.addLineSeries({ color: "#0a84ff", lineWidth: 1.6 });
        sk.setData(oscData.stoch_k);
        const sd = ch.addLineSeries({ color: "#ff9f0a", lineWidth: 1.4 });
        sd.setData(oscData.stoch_d);
      });
    }
    if (activeOscs.includes("adx") && oscData.adx14?.length) {
      addOscPane("ADX / DI+ / DI- (14)", (ch) => {
        const ad = ch.addLineSeries({ color: "#fff", lineWidth: 1.6 });
        ad.setData(oscData.adx14);
        const dp = ch.addLineSeries({ color: "#30d158", lineWidth: 1.3 });
        dp.setData(oscData.di_plus);
        const dm = ch.addLineSeries({ color: "#ff453a", lineWidth: 1.3 });
        dm.setData(oscData.di_minus);
      });
    }
    if (activeOscs.includes("atr") && oscData.atr14?.length) {
      addOscPane("ATR (14) Volatility ($)", (ch) => {
        const s = ch.addLineSeries({ color: "#64d2ff", lineWidth: 1.6 });
        s.setData(oscData.atr14);
      });
    }
    if (activeOscs.includes("obv") && oscData.obv?.length) {
      addOscPane("OBV Cumulative Volume Flow", (ch) => {
        const s = ch.addAreaSeries({ lineColor: "#30d158", topColor: "rgba(48,209,88,0.22)", bottomColor: "rgba(48,209,88,0.01)", lineWidth: 1.6 });
        s.setData(oscData.obv);
      });
    }

    // Bidirectional Sync of Zoom & Pan across Main + All Oscillator Panes + Canvas Drawings
    const allCharts = [mainChart, ...tvState.oscCharts];
    allCharts.forEach((src) => {
      src.timeScale().subscribeVisibleLogicalRangeChange((range) => {
        if (!range || tvState.syncingRange) return;
        tvState.syncingRange = true;
        allCharts.forEach((dst) => {
          if (dst !== src) {
            try { dst.timeScale().setVisibleLogicalRange(range); } catch (_) {}
          }
        });
        redrawCanvas();
        tvState.syncingRange = false;
      });
    });

    mainChart.timeScale().fitContent();
    setTimeout(redrawCanvas, 80);
  }

  function renderDockPanels(d) {
    // 1. News & Earnings Panel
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

    // 2. Watchlist Panel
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

    // 3. Financials & Beat Statement Score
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
    tvState.symbol = sym;
    tvState.timeframe = tf;
    if (document.getElementById("tvpSymInput")) document.getElementById("tvpSymInput").value = sym;
    document.querySelectorAll("#tvpTimeframePills .pill").forEach((p) => p.classList.toggle("active", p.dataset.tvptf === tf));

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

      // Seed Ticket defaults from live ATR 3:1 plan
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
      renderTerminalCharts();
      renderDockPanels(d);
    } catch (err) {
      document.getElementById("tvpLegOhlc").textContent = `Error: ${err.message}`;
    }
  }

  window.initTvChartTerminal = function () {
    if (!tvState.initialized) {
      tvState.initialized = true;
      bindCanvasClick();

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
      document.getElementById("btnTvpIndicators").addEventListener("click", () => {
        document.getElementById("tvpIndMenu").classList.toggle("hidden");
      });
      document.getElementById("btnCloseTvpInd").addEventListener("click", () => {
        document.getElementById("tvpIndMenu").classList.add("hidden");
      });
      document.querySelectorAll("#tvpOverlayChecks input, #tvpOscChecks input").forEach((chk) => {
        chk.addEventListener("change", renderTerminalCharts);
      });
      document.getElementById("btnTvpToggleEarnings").addEventListener("click", (e) => {
        tvState.showEarnings = !tvState.showEarnings;
        e.currentTarget.classList.toggle("active", tvState.showEarnings);
        renderTerminalCharts();
      });
      document.getElementById("btnTvpPlotPlan").addEventListener("click", (e) => {
        tvState.showPlanLines = !tvState.showPlanLines;
        e.currentTarget.classList.toggle("active", tvState.showPlanLines);
        if (tvState.showPlanLines) drawPlanLinesOnChart();
        else clearPlanLines();
      });

      document.querySelectorAll("#tvpDrawingTools .tvp-tool-btn[data-tool]").forEach((b) => {
        b.addEventListener("click", () => setDrawingTool(b.dataset.tool));
      });
      document.getElementById("btnTvpUndoDraw").addEventListener("click", () => {
        tvState.drawings.pop();
        redrawCanvas();
      });
      document.getElementById("btnTvpClearDraw").addEventListener("click", () => {
        tvState.drawings = [];
        tvState.pendingPt = null;
        redrawCanvas();
      });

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

      window.addEventListener("resize", () => {
        const c = document.getElementById("tvpMainChart");
        if (tvState.mainChart && c && c.clientWidth > 0) {
          tvState.mainChart.applyOptions({ width: c.clientWidth });
          tvState.oscCharts.forEach((oc, idx) => {
            const box = document.getElementById("tvpOscContainer")?.children?.[idx];
            if (box) oc.applyOptions({ width: box.clientWidth || c.clientWidth });
          });
          redrawCanvas();
        }
      });
    }
    loadTvTerminalSymbol(tvState.symbol, tvState.timeframe);
  };
})();
