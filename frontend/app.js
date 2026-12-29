/* EarningsEdge + ACF 10-K Unified Dark Dashboard */

const state = {
  activeTab: "dashboard",
  stocks: [],
  settings: {},
  summary: {},
  history: [],
  analytics: null,
  // Default strictly to PASS ONLY & Today + Tomorrow (0-1d)
  dashWindow: "0-1",
  dashTiming: "ALL",
  leadFilter: "0-1",
  statusFilter: "PASS",
  scannerTiming: "ALL",
  searchQuery: "",
  sortField: "days_before_earnings",
  sortAsc: true,
  chartInstance: null,
  currentDrawerTicker: null,
  acfLoadedOnce: false,
  bullishLoadedOnce: false,
  bullishChartInstance: null,
  bullishTimeframe: "1d",
  bullishLibrary: [],
  bullishLibSummary: {},
  bullishLibCat: "ALL",
  recLoadedOnce: false,
  recData: null,
  recSelected: null,
  recEntryMode: "market",
  recFilter: "ALL",
  test5kLoadedOnce: false,
  test5kData: null,
  test5kFilterStatus: "ALL",
  test5kFilterStrategy: "ALL",
  journalLoadedOnce: false,
  journalData: null,
  journalMetric: "pnl",
  journalRole: "ALL",
  researchLoadedOnce: false,
  researchData: null,
};
window.state = state;

const PRESETS = {
  base: {
    preset_name: "Teacher's Base Strategy",
    lookahead_days: 7,
    min_price: 5,
    max_price: 2000,
    rsi_min: 35,
    rsi_max: 65,
    adx_min: 12,
    adx_max: 45,
    dmi_min: -15,
    dmi_max: 15,
    rel_vol_good_threshold: 1.0,
    min_earnings_vol: 3.0,
    max_weekly_vol: 10.0,
    min_inst_ownership: 30,
    max_short_float: 15,
    min_perf_others: 3,
    require_above_ema200: false,
    require_good_rel_vol: false,
    auto_save_history: true,
  },
  strict: {
    preset_name: "Strict High-Conviction",
    lookahead_days: 7,
    min_price: 15,
    max_price: 1500,
    rsi_min: 42,
    rsi_max: 60,
    adx_min: 14,
    adx_max: 32,
    dmi_min: -5,
    dmi_max: 10,
    rel_vol_good_threshold: 1.05,
    min_earnings_vol: 5.0,
    max_weekly_vol: 5.5,
    min_inst_ownership: 55,
    max_short_float: 8,
    min_perf_others: 4,
    require_above_ema200: true,
    require_good_rel_vol: true,
    auto_save_history: true,
  },
  wide: {
    preset_name: "Wide Discovery",
    lookahead_days: 7,
    min_price: 2,
    max_price: 5000,
    rsi_min: 25,
    rsi_max: 75,
    adx_min: 8,
    adx_max: 55,
    dmi_min: -25,
    dmi_max: 25,
    rel_vol_good_threshold: 0.85,
    min_earnings_vol: 1.5,
    max_weekly_vol: 15.0,
    min_inst_ownership: 10,
    max_short_float: 25,
    min_perf_others: 2,
    require_above_ema200: false,
    require_good_rel_vol: false,
    auto_save_history: true,
  },
};

// Formatters
const fmtPrice = (v) => (v == null ? "—" : `$${Number(v).toFixed(2)}`);
const fmtMoney = (v) => (v == null ? "—" : "$" + Number(v).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 }));
const fmtMM = (v) => (v == null ? "—" : "$" + Number(v).toLocaleString(undefined, { maximumFractionDigits: 1 }) + "M");
const fmtPct = (v, showPlus = true) => {
  if (v == null) return "—";
  const n = Number(v);
  const sign = showPlus && n > 0 ? "+" : "";
  return `${sign}${n.toFixed(2)}%`;
};
const fmtAcfPct = (v, signed = false) => {
  if (v == null) return "N/A";
  const p = (Number(v) * 100).toFixed(2) + "%";
  return signed && Number(v) > 0 ? "+" + p : p;
};
const fmtNum = (v, dec = 2) => (v == null ? "—" : Number(v).toFixed(dec));
const fmtCap = (v) => {
  if (v == null) return "—";
  if (v >= 1e12) return `$${(v / 1e12).toFixed(2)}T`;
  if (v >= 1e9) return `$${(v / 1e9).toFixed(2)}B`;
  if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`;
  return `$${Number(v).toLocaleString()}`;
};
const pctClass = (v) => (v == null ? "muted" : Number(v) > 0 ? "text-emerald" : Number(v) < 0 ? "text-rose" : "");

function showToast(msg) {
  const container = document.getElementById("toastContainer");
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  container.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

async function apiFetch(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (!res.ok) {
    const errText = await res.text();
    let detail = "";
    try {
      const parsed = JSON.parse(errText);
      if (parsed.detail) detail = parsed.detail;
    } catch (_) {
      const stripped = errText.trim();
      if (stripped.startsWith("<") || res.status >= 502) {
        detail = `Server busy or warming up (HTTP ${res.status}). Retrying shortly...`;
      } else {
        detail = stripped.slice(0, 220);
      }
    }
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return res.json();
}

// Sidebar & Tab Navigation
function switchTab(tab) {
  state.activeTab = tab;
  if (typeof window.updateMacosWindowTitle === "function") window.updateMacosWindowTitle(tab);
  document.querySelectorAll(".side-link[data-tab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  document.querySelectorAll(".side-sublink[data-tab]").forEach((b) => {
    b.classList.toggle("active", b.dataset.tab === tab);
  });
  document.querySelectorAll(".tab-panel").forEach((p) => {
    p.classList.toggle("active", p.id === `tab-${tab}`);
  });

  if (tab === "history") loadHistory();
  if (tab === "analytics") loadAnalytics();
  if (tab === "calendar") renderCalendar();
  if (tab === "scanner") renderScannerTable();
  if (tab === "agent") loadAgentStatus();
  if (tab === "acf" && !state.acfLoadedOnce) {
    state.acfLoadedOnce = true;
    runAcfAnalyze();
  }
  if (tab === "bullish" && !state.bullishLoadedOnce) {
    state.bullishLoadedOnce = true;
    initBullishTab();
  }
  if (tab === "recommendations" && !state.recLoadedOnce) {
    state.recLoadedOnce = true;
    loadRecommendations(false);
    loadLongSuggestions(false);
  }
  if (tab === "test5k") {
    const firstLoad = !state.test5kLoadedOnce;
    state.test5kLoadedOnce = true;
    loadTest5kDashboard(false);
    if (firstLoad) {
      apiFetch("/api/test5k/sync", { method: "POST" })
        .then((d) => {
          state.test5kData = d;
          if (state.activeTab === "test5k") renderTest5kDashboard(d);
        })
        .catch(() => {});
    }
  }
  if (tab === "journal") {
    const firstLoad = !state.journalLoadedOnce;
    state.journalLoadedOnce = true;
    loadJointJournal(false);
    if (firstLoad) {
      apiFetch("/api/joint-journal/sync", { method: "POST" })
        .then((d) => {
          state.journalData = d;
          if (state.activeTab === "journal") renderJointJournal(d);
        })
        .catch(() => {});
    }
  }
  if (tab === "research") {
    loadResearchSummary();
  }
  if (tab === "tvchart" && typeof window.initTvChartTerminal === "function") {
    window.initTvChartTerminal();
  }
}

document.querySelectorAll("[data-tab]").forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

document.getElementById("btnToggleSidebar").addEventListener("click", () => {
  document.getElementById("appShell").classList.toggle("collapsed");
});

document.getElementById("btnFinAccordion").addEventListener("click", (e) => {
  const btn = e.currentTarget;
  const open = btn.getAttribute("aria-expanded") === "true";
  btn.setAttribute("aria-expanded", String(!open));
  document.getElementById("finAccordionBody").classList.toggle("hidden", open);
});

// Live Scan
async function runScan(forceRefresh = true) {
  const btn = document.getElementById("btnRunScan");
  const lbl = document.getElementById("btnRunScanLabel");
  btn.disabled = true;
  lbl.textContent = "Scanning...";
  document.getElementById("scanStatusText").textContent = "Scanning NYSE / NASDAQ / AMEX...";

  try {
    const data = await apiFetch("/api/scan", {
      method: "POST",
      body: JSON.stringify({ force_refresh: forceRefresh, only_save_passed: true }),
    });
    state.stocks = data.stocks || [];
    state.summary = data.summary || {};
    state.settings = data.settings || {};

    renderAllDashViews();
    refreshHealthBadge();
    if (data.agent) renderAgentTab(data.agent);
    const today1dPass = state.stocks.filter(
      (s) => s.strategy_status === "PASS" && (s.days_before_earnings === 0 || s.days_before_earnings === 1)
    ).length;
    showToast(`Scan complete: ${today1dPass} PASS setups for Today & Tomorrow (${state.summary.passed || 0} total PASS)`);
  } catch (err) {
    showToast(`Scan error: ${err.message}`);
    document.getElementById("scanStatusText").textContent = "Scan error";
  } finally {
    btn.disabled = false;
    lbl.textContent = "Run Live Scan";
  }
}

async function refreshHealthBadge() {
  try {
    const h = await apiFetch("/api/health");
    document.getElementById("kpiHistoryCount").textContent = h.history_count ?? 0;
    document.getElementById("navHistoryBadge").textContent = h.history_count ?? 0;
    const dbEl = document.getElementById("kpiDbBackend");
    if (dbEl && h.db_backend) dbEl.textContent = h.db_backend;
    const agBadge = document.getElementById("navAgentStateBadge");
    if (agBadge && h.agent_state) agBadge.textContent = h.agent_state === "READY" ? "READY" : h.agent_state;
  } catch (_) {}
}

async function loadAgentStatus() {
  try {
    const st = await apiFetch("/api/agent/status");
    renderAgentTab(st);
  } catch (_) {}
}

function renderAgentTab(st) {
  if (!st) return;
  const agBadge = document.getElementById("navAgentStateBadge");
  if (agBadge) agBadge.textContent = st.state || "AUTO";
  const audit = st.audit || {};
  const rejected = audit.rejected_stale || [];
  const cards = document.getElementById("agentStatusCards");
  if (cards) {
    cards.innerHTML = `
      <div class="kpi-box">
        <div class="kpi-top"><span>Agent State &amp; NY Clock</span></div>
        <div class="kpi-mid"><span class="kpi-num" style="font-size:18px;">${st.state}</span><span class="delta-pill pos">${st.market_session || "—"}</span></div>
        <div class="kpi-sub">${st.ny_time || "—"}</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-top"><span>3-Source Calendar Audit</span></div>
        <div class="kpi-mid"><span class="kpi-num">${audit.verified_multi_source_count ?? 0}</span><span class="delta-pill blue">Multi-Source</span></div>
        <div class="kpi-sub">TV: ${audit.tv_count ?? 0} · Nasdaq: ${audit.nasdaq_count ?? 0} · Enriched: ${audit.enriched_count ?? 0}</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-top"><span>Wrong / Stale Dates Caught</span></div>
        <div class="kpi-mid"><span class="kpi-num text-amber">${audit.rejected_stale_count ?? 0}</span><span class="delta-pill ${rejected.length ? "neg" : "pos"}">Filtered Out</span></div>
        <div class="kpi-sub">Blocked conflicting Nasdaq/TV dates</div>
      </div>
      <div class="kpi-box">
        <div class="kpi-top"><span>Sync &amp; Cloud Storage</span></div>
        <div class="kpi-mid"><span class="kpi-num" style="font-size:18px;">${st.db_backend || "—"}</span><span class="delta-pill pos">Cycle #${st.cycle_count ?? 0}</span></div>
        <div class="kpi-sub">Duration: ${st.last_cycle_duration_sec ?? "—"}s · Outcomes updated: ${st.last_outcomes_updated ?? 0}</div>
      </div>
    `;
  }
  const tbody = document.getElementById("agentRejectedBody");
  if (tbody) {
    tbody.innerHTML = rejected.length
      ? rejected
          .map(
            (r) => `
            <tr>
              <td><strong class="mono">${r.ticker}</strong></td>
              <td class="mono text-rose">${r.claimed_date || "—"}</td>
              <td class="mono text-emerald">${r.actual_date || "—"}</td>
              <td class="muted">${r.reason || ""}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="4" class="empty-state">No conflicting dates caught in the latest cycle.</td></tr>`;
  }
}

async function runFullAgentCycle() {
  const btn = document.getElementById("btnRunAgentCycle");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Agent Running...";
  }
  try {
    const data = await apiFetch("/api/agent/run?force_refresh=true&refresh_outcomes=true", { method: "POST" });
    state.stocks = data.stocks || [];
    state.summary = data.summary || {};
    state.settings = data.settings || {};
    renderAllDashViews();
    refreshHealthBadge();
    if (data.agent) renderAgentTab(data.agent);
    showToast(`Agent cycle #${data.agent?.cycle_count ?? ""} finished in ${data.agent?.last_cycle_duration_sec ?? ""}s`);
  } catch (err) {
    showToast(`Agent error: ${err.message}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Run Full Agent Cycle";
    }
  }
}

function renderAllDashViews() {
  updateDashboardMetrics();
  renderDashTable();
  renderScannerTable();
  renderCalendar();
}

function filterByWindow(list, win) {
  if (win === "0-1") return list.filter((s) => s.days_before_earnings === 0 || s.days_before_earnings === 1);
  if (win === "1") return list.filter((s) => s.days_before_earnings === 1);
  if (win === "0") return list.filter((s) => s.days_before_earnings === 0);
  return list;
}

function updateDashboardMetrics() {
  const today1dAll = state.stocks.filter((s) => s.days_before_earnings === 0 || s.days_before_earnings === 1);
  const today1dPass = today1dAll.filter((s) => s.strategy_status === "PASS");
  const tomorrowAll = state.stocks.filter((s) => s.days_before_earnings === 1);
  const tomorrowPass = tomorrowAll.filter((s) => s.strategy_status === "PASS");
  const todayAll = state.stocks.filter((s) => s.days_before_earnings === 0);
  const todayPass = todayAll.filter((s) => s.strategy_status === "PASS");

  document.getElementById("navTodayTomorrowBadge").textContent = today1dPass.length;
  document.getElementById("bellDot").classList.toggle("hidden", today1dPass.length === 0);

  document.getElementById("kpiFilteredToday1d").textContent = today1dPass.length;
  const passPctToday1d = today1dAll.length ? Math.round((today1dPass.length / today1dAll.length) * 100) : 0;
  document.getElementById("kpiPassRateBadge").textContent = `${passPctToday1d}% PASS`;
  document.getElementById("kpiFilteredSub").textContent = `from ${today1dAll.length} reporting Today + 1D`;

  const tomBmo = tomorrowPass.filter((s) => s.report_timing === "BMO").length;
  const tomAmc = tomorrowPass.filter((s) => s.report_timing === "AMC").length;
  document.getElementById("kpiTomorrowPass").textContent = tomorrowPass.length;
  document.getElementById("kpiTomorrowSplitPill").textContent = `BMO ${tomBmo} / AMC ${tomAmc}`;
  document.getElementById("kpiTomorrowSub").textContent = `out of ${tomorrowAll.length} reporting tomorrow`;

  const todBmo = todayPass.filter((s) => s.report_timing === "BMO").length;
  const todAmc = todayPass.filter((s) => s.report_timing === "AMC").length;
  document.getElementById("kpiTodayPass").textContent = todayPass.length;
  document.getElementById("kpiTodaySplitPill").textContent = `BMO ${todBmo} / AMC ${todAmc}`;
  document.getElementById("kpiTodaySub").textContent = `out of ${todayAll.length} reporting today`;

  const s = state.summary;
  document.getElementById("scanStatusText").textContent = s.scanned_at
    ? `Scanned ${s.scanned_at} · ${state.settings.preset_name || "Base"}`
    : "Ready";

  // Populate macOS Dashboard Command Deck in plain-English visuals
  const ignCount = today1dAll.filter((x) => x.ignition_status === "IGNITION").length;
  const sigEl = document.getElementById("deckTileSignals");
  if (sigEl) {
    sigEl.textContent = `${today1dPass.length} Passed · ${ignCount} Ignition Rockets`;
  }
  if (!state._dashMacroFetched) {
    state._dashMacroFetched = true;
    apiFetch("/api/macro")
      .then((m) => {
        const hl = document.getElementById("dashMacroHeadline");
        const mMain = document.getElementById("deckTileMacro");
        const mDesc = document.getElementById("deckTileMacroDesc");
        const mBadge = document.getElementById("deckMacroBadge");
        if (hl && m.plain_summary) hl.textContent = m.plain_summary;
        if (mBadge && m.regime) mBadge.textContent = m.regime;
        if (mMain && m.spx?.price) mMain.textContent = `S&P 500: ${Number(m.spx.price).toLocaleString()} (${m.spx.change_5d_pct >= 0 ? "+" : ""}${m.spx.change_5d_pct}%)`;
        if (mDesc && m.preferred_style) mDesc.textContent = `Current market favors: ${m.preferred_style}`;
      })
      .catch(() => {});
    apiFetch("/api/test5k")
      .then((t) => {
        const jEl = document.getElementById("deckTileJournal");
        if (jEl && t?.account) {
          jEl.textContent = `$${Number(t.account.equity).toLocaleString()} Equity · ${t.account.open_count}/${t.account.max_positions} Open`;
        }
      })
      .catch(() => {});
  }

  // Bento Headline & Sub-Strip (based on active dashWindow, PASS only)
  const activePass = filterByWindow(state.stocks, state.dashWindow).filter((x) => x.strategy_status === "PASS");
  const avgScore = activePass.length
    ? (activePass.reduce((acc, x) => acc + (x.strategy_score || 0), 0) / activePass.length).toFixed(1)
    : "—";
  document.getElementById("bentoHeadlineStat").textContent = `${activePass.length} Setups`;
  document.getElementById("bentoAvgScorePill").textContent = `Avg Score ${avgScore}/11`;

  document.getElementById("segBmo").textContent = activePass.filter((x) => x.report_timing === "BMO").length;
  document.getElementById("segAmc").textContent = activePass.filter((x) => x.report_timing === "AMC").length;
  document.getElementById("segEma").textContent = activePass.filter((x) => x.above_ema_200 === true).length;

  renderBentoTrendChart();
  renderActiveDaysBarChart();
  renderPassRateGauge();
}

function renderBentoTrendChart() {
  const box = document.getElementById("bentoTrendChart");
  const byDay = {};
  for (const s of state.stocks) {
    const d = s.earnings_date;
    if (!d) continue;
    if (!byDay[d]) byDay[d] = { total: 0, passed: 0 };
    byDay[d].total += 1;
    if (s.strategy_status === "PASS") byDay[d].passed += 1;
  }
  const dates = Object.keys(byDay).sort().slice(0, 7);
  if (dates.length < 2) {
    box.innerHTML = `<div class="empty-state" style="padding:50px;">Not enough dates to plot chart</div>`;
    return;
  }

  const w = 620, h = 165, pl = 34, pr = 16, pt = 14, pb = 26;
  const pw = w - pl - pr, ph = h - pt - pb;
  const maxVal = Math.max(...dates.map((d) => byDay[d].total), 5);

  const x = (i) => pl + (i / (dates.length - 1)) * pw;
  const y = (v) => pt + ph - (v / maxVal) * ph;

  const passPts = dates.map((d, i) => [x(i), y(byDay[d].passed)]);
  const totPts = dates.map((d, i) => [x(i), y(byDay[d].total)]);

  const linePass = passPts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ");
  const lineTot = totPts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ");
  const areaPass = `M ${passPts[0][0].toFixed(1)},${(pt + ph).toFixed(1)} ` +
    passPts.map((p) => `L ${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ") +
    ` L ${passPts[passPts.length - 1][0].toFixed(1)},${(pt + ph).toFixed(1)} Z`;

  let grid = "";
  for (let k = 0; k <= 3; k++) {
    const val = (k / 3) * maxVal;
    const yy = y(val);
    grid += `<line x1="${pl}" y1="${yy.toFixed(1)}" x2="${pl + pw}" y2="${yy.toFixed(1)}" stroke="rgba(148,163,184,0.1)" stroke-width="1"/>`;
    grid += `<text x="${pl - 6}" y="${(yy + 3).toFixed(1)}" text-anchor="end" font-size="10" fill="#64748b">${Math.round(val)}</text>`;
  }

  const xLabels = dates.map((d, i) =>
    `<text x="${x(i).toFixed(1)}" y="${h - 6}" text-anchor="middle" font-size="10" fill="#64748b">${d.slice(5)}</text>`
  ).join("");

  box.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">
      <defs>
        <linearGradient id="passGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#3b82f6" stop-opacity="0.32"/>
          <stop offset="100%" stop-color="#3b82f6" stop-opacity="0.0"/>
        </linearGradient>
      </defs>
      ${grid}
      <path d="${areaPass}" fill="url(#passGrad)"/>
      <polyline fill="none" stroke="#64748b" stroke-width="1.5" stroke-dasharray="4 4" points="${lineTot}"/>
      <polyline fill="none" stroke="#3b82f6" stroke-width="2.4" points="${linePass}"/>
      ${passPts.map((p) => `<circle cx="${p[0].toFixed(1)}" cy="${p[1].toFixed(1)}" r="3.2" fill="#3b82f6" stroke="#111827" stroke-width="1.5"/>`).join("")}
      ${xLabels}
    </svg>`;
}

function renderActiveDaysBarChart() {
  const box = document.getElementById("activeDaysChart");
  const byDay = {};
  for (const s of state.stocks) {
    if (s.strategy_status !== "PASS" || !s.earnings_date) continue;
    byDay[s.earnings_date] = (byDay[s.earnings_date] || 0) + 1;
  }
  const dates = Object.keys(byDay).sort().slice(0, 7);
  if (!dates.length) {
    box.innerHTML = `<div class="empty-state" style="padding:35px;">No PASS setups</div>`;
    return;
  }
  const maxC = Math.max(...dates.map((d) => byDay[d]), 1);
  const w = 320, h = 140, pt = 20, pb = 24, pl = 10, pr = 10;
  const pw = w - pl - pr, ph = h - pt - pb;
  const slot = pw / dates.length;
  const bw = Math.min(26, slot * 0.62);

  let svg = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">`;
  dates.forEach((d, i) => {
    const cnt = byDay[d];
    const isPeak = cnt === maxC;
    const bh = Math.max(8, (cnt / maxC) * ph);
    const bx = pl + i * slot + (slot - bw) / 2;
    const by = pt + ph - bh;
    const fill = isPeak ? "#3b82f6" : "#1e293b";
    svg += `<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="6" fill="${fill}"/>`;
    svg += `<text x="${(bx + bw / 2).toFixed(1)}" y="${(by - 5).toFixed(1)}" text-anchor="middle" font-size="10.5" font-weight="${isPeak ? "700" : "500"}" fill="${isPeak ? "#f8fafc" : "#64748b"}">${cnt}</text>`;
    svg += `<text x="${(bx + bw / 2).toFixed(1)}" y="${h - 6}" text-anchor="middle" font-size="9.5" fill="#64748b">${d.slice(5)}</text>`;
  });
  svg += `</svg>`;
  box.innerHTML = svg;
}

function renderPassRateGauge() {
  const box = document.getElementById("passRateGauge");
  const winList = filterByWindow(state.stocks, state.dashWindow);
  const passCount = winList.filter((s) => s.strategy_status === "PASS").length;
  const pct = winList.length ? Math.round((passCount / winList.length) * 100) : 0;

  const totalTicks = 28;
  const activeTicks = Math.round((pct / 100) * totalTicks);
  const cx = 130, cy = 112, r1 = 76, r2 = 96;
  let ticks = "";
  for (let i = 0; i < totalTicks; i++) {
    const angle = Math.PI + (i / (totalTicks - 1)) * Math.PI;
    const x1 = cx + Math.cos(angle) * r1;
    const y1 = cy + Math.sin(angle) * r1;
    const x2 = cx + Math.cos(angle) * r2;
    const y2 = cy + Math.sin(angle) * r2;
    const color = i < activeTicks ? "#10b981" : "#1e293b";
    ticks += `<line x1="${x1.toFixed(1)}" y1="${y1.toFixed(1)}" x2="${x2.toFixed(1)}" y2="${y2.toFixed(1)}" stroke="${color}" stroke-width="4.5" stroke-linecap="round"/>`;
  }

  box.innerHTML = `
    <svg viewBox="0 0 260 128" width="240" height="122">
      ${ticks}
      <text x="${cx}" y="${cy - 18}" text-anchor="middle" font-size="28" font-weight="700" font-family="JetBrains Mono, monospace" fill="#f8fafc">${pct}%</text>
      <text x="${cx}" y="${cy + 2}" text-anchor="middle" font-size="11" fill="#8b9bb4">${passCount} of ${winList.length} passed filters</text>
    </svg>
  `;
}

// Shared Row Renderer (15 Strategy Columns)
function timingBadge(timing) {
  if (timing === "BMO") return `<span class="badge badge-bmo">BMO</span>`;
  if (timing === "AMC") return `<span class="badge badge-amc">AMC</span>`;
  return `<span class="badge badge-tbd">TBD</span>`;
}

function statusBadge(status, score, maxScore) {
  const sc = score != null ? ` ${score}/${maxScore}` : "";
  if (status === "PASS") return `<span class="badge badge-pass">PASS${sc}</span>`;
  if (status === "WATCHLIST") return `<span class="badge badge-watch">WATCH${sc}</span>`;
  return `<span class="badge badge-fail">FAIL${sc}</span>`;
}

function renderPerfDots(score, total = 6) {
  if (score == null) return `<span class="muted">—</span>`;
  let dots = "";
  for (let i = 1; i <= total; i++) dots += `<span class="dot ${i <= score ? "on" : ""}"></span>`;
  return `<div class="dots-bar">${dots}<span class="mono" style="margin-left:5px;">${score}/${total}</span></div>`;
}

function renderStrategyRows(rows, tbodyEl, emptyMsg) {
  if (!rows.length) {
    tbodyEl.innerHTML = `<tr><td colspan="16" class="empty-state">${emptyMsg}</td></tr>`;
    return;
  }

  tbodyEl.innerHTML = rows
    .map((s) => {
      const leadTag =
        s.days_before_earnings === 1
          ? `<span class="badge badge-tomorrow">1d before</span>`
          : s.days_before_earnings === 0
          ? `<span class="badge badge-watch">Today</span>`
          : `<span class="muted mono" style="font-size:11px;">T-${s.days_before_earnings}d</span>`;

      const emaArrow =
        s.above_ema_200 === true
          ? `<span class="text-emerald">▲</span>`
          : s.above_ema_200 === false
          ? `<span class="text-rose">▼</span>`
          : "";

      const emaDiffPct =
        s.price != null && s.ema_200 != null && s.ema_200 > 0
          ? (((s.price - s.ema_200) / s.ema_200) * 100).toFixed(1)
          : null;
      const emaDistHtml =
        emaDiffPct != null
          ? `<span class="ema-dist ${Number(emaDiffPct) >= 0 ? "text-emerald" : "text-rose"}">${Number(emaDiffPct) >= 0 ? "+" : ""}${emaDiffPct}%</span>`
          : "";

      const rsiCellHtml =
        s.rsi != null
          ? `<div class="rsi-cell">
               <span>${fmtNum(s.rsi, 2)}</span>
               <div class="rsi-track" title="Target RSI Zone 35–65">
                 <div class="rsi-zone"></div>
                 <div class="rsi-dot" style="left:${Math.max(4, Math.min(96, s.rsi))}%;"></div>
               </div>
             </div>`
          : "—";

      const relVolBadge =
        s.rel_vol_label === "GOOD"
          ? `<span class="badge badge-pass">GOOD ${s.rel_vol_ratio ?? ""}x</span>`
          : s.rel_vol_label === "BAD"
          ? `<span class="badge badge-fail">BAD ${s.rel_vol_ratio ?? ""}x</span>`
          : `<span class="muted">—</span>`;

      const srcText = (s.date_sources || []).join("+");
      const srcBadge = srcText
        ? `<span class="muted mono" style="font-size:10px;" title="Verified by ${srcText}">✓ ${srcText}</span>`
        : "";
      const igBadge =
        s.ignition_status === "IGNITION"
          ? `<div style="margin-top:3px;"><span class="badge badge-watch" style="font-size:9.5px;background:rgba(245,158,11,0.22);color:#fcd34d;" title="${(s.ignition_reasons || []).join(' · ')}">IGNITION ${s.ignition_score || 0}</span></div>`
          : "";

      return `
        <tr data-ticker="${s.ticker}" data-date="${s.earnings_date || ""}" data-timing="${s.report_timing || "TBD"}">
          <td>
            <div class="mono" style="font-size:12px;">${s.earnings_date || "—"} ${srcBadge}</div>
            <div style="display:flex;gap:5px;margin-top:3px;align-items:center;">${timingBadge(s.report_timing)} ${leadTag}</div>
          </td>
          <td>
            <div class="ticker-cell">
              <div class="ticker-sym">${s.ticker} <span class="exch-tag">${s.exchange || "US"}</span></div>
              <div class="company-sub">${s.company_name || ""}</div>
            </div>
          </td>
          <td class="num">${fmtPrice(s.price)}</td>
          <td class="num ${pctClass(s.perf_quarter)}">${fmtPct(s.perf_quarter)}</td>
          <td class="num">${s.earnings_volatility != null ? `${s.earnings_volatility.toFixed(2)}%` : "—"}</td>
          <td class="num ${s.dmi > 0 ? "text-emerald" : s.dmi < 0 ? "text-rose" : ""}">${s.dmi != null ? (s.dmi > 0 ? `+${s.dmi}` : s.dmi) : "—"}</td>
          <td class="num">${fmtNum(s.adx, 2)}</td>
          <td class="num">${rsiCellHtml}</td>
          <td>${relVolBadge}${s.vol_2d_vs_prior3d ? `<div class="muted" style="font-size:10px;">2d/3d: ${s.vol_2d_vs_prior3d}x ${s.up_vol_surge ? "▲" : ""}</div>` : ""}</td>
          <td class="num">${s.volatility_weekly != null ? `${s.volatility_weekly.toFixed(2)}%` : "—"}</td>
          <td class="num">${emaArrow} ${fmtPrice(s.ema_200)}${emaDistHtml}</td>
          <td class="num">${s.shares_float != null ? `${s.shares_float.toFixed(1)}M` : "—"}</td>
          <td class="num">${s.inst_ownership != null ? `${s.inst_ownership.toFixed(1)}%` : "—"}</td>
          <td class="num">${s.short_float != null ? `${s.short_float.toFixed(2)}%` : "—"}</td>
          <td>${renderPerfDots(s.perf_others_score, s.perf_others_total || 6)}</td>
          <td>${statusBadge(s.strategy_status, s.strategy_score, s.strategy_max_score)}${igBadge}</td>
        </tr>`;
    })
    .join("");

  tbodyEl.querySelectorAll("tr[data-ticker]").forEach((tr) => {
    tr.addEventListener("click", () => {
      openStockDrawer(tr.dataset.ticker, tr.dataset.date, tr.dataset.timing);
    });
  });
}

function sortList(list) {
  return [...list].sort((a, b) => {
    const av = a[state.sortField];
    const bv = b[state.sortField];
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    if (typeof av === "string") return state.sortAsc ? av.localeCompare(bv) : bv.localeCompare(av);
    return state.sortAsc ? av - bv : bv - av;
  });
}

function applySearch(list) {
  if (!state.searchQuery) return list;
  const q = state.searchQuery.toLowerCase();
  return list.filter(
    (s) => (s.ticker || "").toLowerCase().includes(q) || (s.company_name || "").toLowerCase().includes(q)
  );
}

// Dashboard Table: Strictly PASS ONLY + active dashWindow (defaults to Today & +1 Day)
function renderDashTable() {
  let rows = filterByWindow(state.stocks, state.dashWindow).filter((s) => s.strategy_status === "PASS");
  if (state.dashTiming !== "ALL") rows = rows.filter((s) => s.report_timing === state.dashTiming);
  rows = sortList(applySearch(rows));

  const titleMap = {
    "0-1": "Filtered Earnings Setups (Today & 1 Day Before — PASS Only)",
    "1": "Filtered Earnings Setups (1 Day Before / Next Trading Day — PASS Only)",
    "0": "Filtered Earnings Setups (Reporting Today — PASS Only)",
    "all": "Filtered Earnings Setups (Full 5–7 Day Window — PASS Only)",
  };
  document.getElementById("dashTableTitle").textContent = titleMap[state.dashWindow] || titleMap["0-1"];
  const emptyMsg = state.searchQuery
    ? `No Today/Tomorrow PASS setup matches "${state.searchQuery}". <button class="btn-outline-pill" style="margin-left:8px;" onclick="openStockDrawer('${state.searchQuery.toUpperCase()}', '', 'TBD')">Inspect ${state.searchQuery.toUpperCase()} Anyway</button>`
    : "No companies passed all strategy filters for this window. You can adjust rules or check the 5–7 Day Window.";
  renderStrategyRows(
    rows,
    document.getElementById("dashTableBody"),
    emptyMsg
  );
}

// Scanner Tab Table (also defaults to Today & 1D + PASS Only)
function renderScannerTable() {
  let rows = filterByWindow(state.stocks, state.leadFilter);
  if (state.statusFilter === "PASS") rows = rows.filter((s) => s.strategy_status === "PASS");
  else if (state.statusFilter === "IGNITION") rows = rows.filter((s) => s.ignition_status === "IGNITION" || s.ignition_status === "WATCH");
  else if (state.statusFilter === "MATCHING") rows = rows.filter((s) => s.strategy_status === "PASS" || s.strategy_status === "WATCHLIST" || s.ignition_status === "IGNITION");
  if (state.scannerTiming !== "ALL") rows = rows.filter((s) => s.report_timing === state.scannerTiming);
  rows = sortList(applySearch(rows));

  renderStrategyRows(
    rows,
    document.getElementById("scannerTableBody"),
    "No companies match the active filters."
  );
}

// Calendar View
function renderCalendar() {
  const grid = document.getElementById("calendarGrid");
  const onlyPassed = document.getElementById("calOnlyPassed").checked;
  const list = onlyPassed ? state.stocks.filter((s) => s.strategy_status === "PASS") : state.stocks;

  if (!list.length) {
    grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;">No PASS stocks in the upcoming 5–7 day calendar.</div>`;
    return;
  }

  const byDate = {};
  for (const s of list) {
    const d = s.earnings_date || "Unknown";
    if (!byDate[d]) byDate[d] = [];
    byDate[d].push(s);
  }

  grid.innerHTML = Object.keys(byDate)
    .sort()
    .map((d) => {
      const items = byDate[d];
      const daysAway = items[0]?.days_before_earnings ?? 0;
      const isTomorrow = daysAway === 1;
      const bmo = items.filter((x) => x.report_timing === "BMO");
      const amc = items.filter((x) => x.report_timing === "AMC");
      const tbd = items.filter((x) => x.report_timing !== "BMO" && x.report_timing !== "AMC");

      const grp = (title, arr) =>
        !arr.length
          ? ""
          : `<div>
              <div class="cal-session-label">${title} (${arr.length})</div>
              <div style="display:flex;flex-direction:column;gap:5px;">
                ${arr
                  .map(
                    (x) => `<div class="cal-item" data-ticker="${x.ticker}" data-date="${x.earnings_date}" data-timing="${x.report_timing}">
                      <div><strong class="mono" style="color:#fff;">${x.ticker}</strong> <span class="muted" style="font-size:11px;">${fmtPrice(x.price)}</span></div>
                      <div style="display:flex;gap:6px;align-items:center;">
                        <span class="mono muted" style="font-size:11px;">RSI ${fmtNum(x.rsi, 0)}</span>
                        ${statusBadge(x.strategy_status, x.strategy_score, x.strategy_max_score)}
                      </div>
                    </div>`
                  )
                  .join("")}
              </div>
            </div>`;

      return `
        <div class="cal-day-card ${isTomorrow ? "is-tomorrow" : ""}">
          <div class="cal-day-head">
            <div>
              <div class="mono" style="font-weight:700;">${d}</div>
              <div class="muted" style="font-size:11px;">${isTomorrow ? "1 Day Before (Tomorrow)" : daysAway === 0 ? "Reporting Today" : `${daysAway} Trading Days Ahead`}</div>
            </div>
            <span class="badge ${isTomorrow ? "badge-tomorrow" : "badge-tbd"}">${items.length} tickers</span>
          </div>
          <div class="cal-day-body">
            ${grp("Pre-Market (BMO)", bmo)}
            ${grp("After-Market (AMC)", amc)}
            ${grp("Timing TBD", tbd)}
          </div>
        </div>`;
    })
    .join("");

  grid.querySelectorAll(".cal-item").forEach((el) => {
    el.addEventListener("click", () => openStockDrawer(el.dataset.ticker, el.dataset.date, el.dataset.timing));
  });
}

// Stock Intelligence Drawer
async function openStockDrawer(ticker, earningsDate, timing) {
  state.currentDrawerTicker = ticker;
  const backdrop = document.getElementById("stockDrawerBackdrop");
  backdrop.classList.remove("hidden");
  document.getElementById("drawerTicker").textContent = ticker;
  document.getElementById("drawerCompany").textContent = "Loading chart & financial background...";
  document.getElementById("drawerTvLink").href = `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(ticker)}`;

  try {
    const q = new URLSearchParams();
    if (earningsDate) q.set("earnings_date", earningsDate);
    if (timing) q.set("timing", timing);
    const d = await apiFetch(`/api/ticker/${encodeURIComponent(ticker)}?${q.toString()}`);

    document.getElementById("drawerCompany").textContent = `${d.company_name || ticker} · ${d.sector || "N/A"} / ${d.industry || "N/A"}`;
    document.getElementById("drawerExchange").textContent = d.exchange || "US";
    document.getElementById("drawerExchange").className = "badge badge-tbd";

    const tmBadge = document.getElementById("drawerTiming");
    tmBadge.textContent = `${d.earnings_date || "Upcoming"} (${d.report_timing || "TBD"})`;
    tmBadge.className = `badge ${d.report_timing === "BMO" ? "badge-bmo" : d.report_timing === "AMC" ? "badge-amc" : "badge-tbd"}`;

    const stBadge = document.getElementById("drawerStatus");
    stBadge.textContent = `${d.strategy_status} ${d.strategy_score}/${d.strategy_max_score}`;
    stBadge.className = `badge ${d.strategy_status === "PASS" ? "badge-pass" : d.strategy_status === "WATCHLIST" ? "badge-watch" : "badge-fail"}`;

    renderDrawerChart(d.candles || [], d.ema_200_series || [], d.bullish_analysis?.markers || []);
    document.getElementById("drawerChartMeta").textContent = `Price ${fmtPrice(d.price)} | EMA 200 ${fmtPrice(d.ema_200)}`;

    const ba = d.bullish_analysis;
    const bChips = document.getElementById("drawerBullishChips");
    if (bChips) {
      if (!ba || !ba.active_signals?.length) {
        bChips.innerHTML = `<span class="badge badge-tbd">${ba?.verdict || "NO ACTIVE SIGNAL"} · Score ${ba?.confluence_score ?? 0}/100</span>`;
      } else {
        bChips.innerHTML = [
          `<span class="badge ${ba.verdict === "HIGH CONVICTION" ? "badge-pass" : "badge-watch"}">${ba.verdict} (${ba.confluence_score}/100)</span>`,
          ...ba.active_signals.map((s) => `<span class="badge badge-pass">✓ ${s.pattern} · ${s.winrate_20d}% WR (${s.bars_ago === 0 ? "Today" : s.bars_ago + "d ago"})</span>`),
        ].join("");
      }
    }

    const chips = [
      ...(d.passed_rules || []).map((r) => `<span class="badge badge-pass">✓ ${r}</span>`),
      ...(d.failed_rules || []).map((r) => `<span class="badge badge-fail">✕ ${r}</span>`),
    ];
    document.getElementById("drawerRuleChips").innerHTML = chips.join("") || `<span class="muted">No rules evaluated</span>`;

    const techItems = [
      ["Price", fmtPrice(d.price)],
      ["EMA 200", `${fmtPrice(d.ema_200)} (${d.above_ema_200 ? "Above" : "Below"})`],
      ["RSI (14)", fmtNum(d.rsi, 2)],
      ["ADX (14)", fmtNum(d.adx, 2)],
      ["DMI (DI+ - DI-)", d.dmi != null ? `${d.dmi} (${d.di_plus}/${d.di_minus})` : "—"],
      ["Relative Volume", `${d.rel_vol_label} (${d.rel_vol_ratio ?? "—"}x)`],
      ["Earnings Vol", d.earnings_volatility != null ? `${d.earnings_volatility}%` : "—"],
      ["Weekly Vol", d.volatility_weekly != null ? `${d.volatility_weekly}%` : "—"],
      ["Perf Others", d.perf_others_score != null ? `${d.perf_others_score}/${d.perf_others_total}` : "—"],
    ];
    document.getElementById("drawerTechGrid").innerHTML = techItems
      .map(([k, v]) => `<div class="metric-cell"><div class="m-label">${k}</div><div class="m-val">${v}</div></div>`)
      .join("");

    const finItems = [
      ["Market Cap", fmtCap(d.market_cap)],
      ["Trailing / Fwd P/E", `${fmtNum(d.pe_ratio, 1)} / ${fmtNum(d.forward_pe, 1)}`],
      ["Revenue Growth", fmtPct(d.revenue_growth)],
      ["Profit Margin", fmtPct(d.profit_margin)],
      ["Operating Margin", fmtPct(d.operating_margin)],
      ["Debt / Equity", fmtNum(d.debt_to_equity, 1)],
      ["Free Cash Flow", fmtCap(d.free_cash_flow)],
      ["Cash / Debt", `${fmtCap(d.total_cash)} / ${fmtCap(d.total_debt)}`],
      ["Fin Health & Beat Streak", `${d.fin_score ?? "—"}/100 (${d.beat_rate_pct != null ? `${d.beat_rate_pct}% beat` : "—"})`],
      ["2-3d Pre-Earn Vol Surge", `${d.vol_2d_vs_prior3d ?? "—"}x ${d.up_vol_surge ? "(Up-Close Surge)" : ""}`],
      ["Analyst Target", `${fmtPrice(d.target_mean_price)} (${d.recommendation || "—"})`],
    ];
    document.getElementById("drawerFinGrid").innerHTML =
      finItems.map(([k, v]) => `<div class="metric-cell"><div class="m-label">${k}</div><div class="m-val">${v}</div></div>`).join("") +
      (d.fin_opinion ? `<div class="why-taken-inline" style="grid-column:1/-1;margin-top:6px;"><strong>Financial Statement Opinion:</strong> ${escHtml(d.fin_opinion)}</div>` : "");

    const pe = d.past_earnings || [];
    document.getElementById("drawerPastEarnings").innerHTML = !pe.length
      ? `<div style="padding:12px;" class="muted">No past earnings dates available.</div>`
      : `<table class="data-table">
          <thead><tr><th>Date</th><th class="num">EPS Est</th><th class="num">Reported</th><th class="num">Surprise %</th><th class="num">1D Move %</th></tr></thead>
          <tbody>
            ${pe
              .map(
                (r) => `<tr>
                  <td class="mono">${r.date}</td>
                  <td class="num">${r.eps_estimate ?? "—"}</td>
                  <td class="num">${r.reported_eps ?? "—"}</td>
                  <td class="num ${pctClass(r.surprise_pct)}">${fmtPct(r.surprise_pct)}</td>
                  <td class="num ${pctClass(r.price_move_pct)}">${fmtPct(r.price_move_pct)}</td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>`;
  } catch (err) {
    document.getElementById("drawerCompany").textContent = `Error: ${err.message}`;
  }
}

document.getElementById("btnDrawerOpenTvChart")?.addEventListener("click", () => {
  if (!state.currentDrawerTicker) return;
  document.getElementById("stockDrawerBackdrop").classList.add("hidden");
  if (typeof window.openInTvTerminal === "function") window.openInTvTerminal(state.currentDrawerTicker);
});

document.getElementById("btnDrawerOpenBullish").addEventListener("click", () => {
  if (!state.currentDrawerTicker) return;
  document.getElementById("stockDrawerBackdrop").classList.add("hidden");
  document.getElementById("bullishSymInput").value = state.currentDrawerTicker;
  state.bullishLoadedOnce = true;
  switchTab("bullish");
  loadBullishLibrary();
  runBullishAnalyze();
});

document.getElementById("btnDrawerRunAcf").addEventListener("click", () => {
  if (!state.currentDrawerTicker) return;
  document.getElementById("stockDrawerBackdrop").classList.add("hidden");
  document.getElementById("acfSymInput").value = state.currentDrawerTicker;
  document.getElementById("acfPeerInput").value = "";
  state.acfLoadedOnce = true;
  switchTab("acf");
  runAcfAnalyze();
});

function renderDrawerChart(candles, emaSeries, markers = []) {
  const container = document.getElementById("tvChartContainer");
  container.innerHTML = "";
  if (state.chartInstance) {
    state.chartInstance.remove();
    state.chartInstance = null;
  }
  if (!window.LightweightCharts || !candles.length) {
    container.innerHTML = `<div class="empty-state">Chart unavailable</div>`;
    return;
  }
  const chart = LightweightCharts.createChart(container, {
    layout: { background: { color: "#111827" }, textColor: "#94a3b8" },
    grid: { vertLines: { color: "rgba(148,163,184,0.08)" }, horzLines: { color: "rgba(148,163,184,0.08)" } },
    rightPriceScale: { borderColor: "rgba(148,163,184,0.2)" },
    timeScale: { borderColor: "rgba(148,163,184,0.2)" },
    width: container.clientWidth || 600,
    height: 240,
  });
  state.chartInstance = chart;
  const candleSeries = chart.addCandlestickSeries({
    upColor: "#10b981",
    downColor: "#f43f5e",
    borderVisible: false,
    wickUpColor: "#10b981",
    wickDownColor: "#f43f5e",
  });
  candleSeries.setData(candles);
  if (markers.length) {
    candleSeries.setMarkers(markers);
  }
  if (emaSeries.length) {
    const emaLine = chart.addLineSeries({ color: "#3b82f6", lineWidth: 2, title: "EMA 200" });
    emaLine.setData(emaSeries);
  }
  chart.timeScale().fitContent();
}

document.getElementById("btnCloseDrawer").addEventListener("click", () => document.getElementById("stockDrawerBackdrop").classList.add("hidden"));
document.getElementById("stockDrawerBackdrop").addEventListener("click", (e) => {
  if (e.target.id === "stockDrawerBackdrop") e.target.classList.add("hidden");
});

// ==========================================
// ACF 10-K VALUATION ENGINE (from acf-stock-analyzer)
// ==========================================
function acfSignalClass(sig) {
  if ((sig || "").includes("BUY")) return "badge-pass";
  if ((sig || "").includes("WATCHLIST")) return "badge-watch";
  return "badge-fail";
}

function renderAcfPriceChart(m) {
  const box = document.getElementById("acfPriceChart");
  const pts = m.statements.daily_prices || [];
  if (pts.length < 5) {
    box.innerHTML = `<div class="muted" style="padding:40px;text-align:center;">Daily price series unavailable. Live Price: ${fmtMoney(m.live_price)}</div>`;
    return;
  }
  const closes = pts.map((p) => p[1]);
  const w = 560, h = 210, pl = 48, pr = 16, pt = 14, pb = 28;
  const pw = w - pl - pr, ph = h - pt - pb;
  const sma50Line = closes.map((_, i) => {
    const sl = closes.slice(Math.max(0, i - 49), i + 1);
    return sl.reduce((a, b) => a + b, 0) / sl.length;
  });
  const allY = [...closes, m.technicals.sma200 || closes[0]];
  const mn = Math.min(...allY) * 0.96, mx = Math.max(...allY) * 1.04;
  const rng = mx - mn || 1;
  const xMap = (i) => pl + (i / (closes.length - 1)) * pw;
  const yMap = (v) => pt + ph - ((v - mn) / rng) * ph;
  const pLine = closes.map((v, i) => `${xMap(i).toFixed(1)},${yMap(v).toFixed(1)}`).join(" ");
  const sLine = sma50Line.map((v, i) => `${xMap(i).toFixed(1)},${yMap(v).toFixed(1)}`).join(" ");
  const y200 = yMap(m.technicals.sma200);

  let grid = "";
  for (let k = 0; k <= 4; k++) {
    const val = mn + (k / 4) * rng;
    const yy = yMap(val);
    grid += `<line x1="${pl}" y1="${yy.toFixed(1)}" x2="${pl + pw}" y2="${yy.toFixed(1)}" stroke="rgba(148,163,184,0.12)" stroke-width="1"/>`;
    grid += `<text x="${pl - 6}" y="${(yy + 3).toFixed(1)}" text-anchor="end" font-size="10" fill="#8b9bb4">$${val.toFixed(0)}</text>`;
  }
  box.innerHTML = `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">
      ${grid}
      <line x1="${pl}" y1="${y200.toFixed(1)}" x2="${pl + pw}" y2="${y200.toFixed(1)}" stroke="#f59e0b" stroke-width="1.4" stroke-dasharray="4 3"/>
      <polyline fill="none" stroke="#3b82f6" stroke-width="1.5" stroke-dasharray="2 2" points="${sLine}"/>
      <polyline fill="none" stroke="#10b981" stroke-width="2.2" points="${pLine}"/>
      <text x="${pl + 4}" y="${h - 6}" font-size="10.5" fill="#10b981">— Price ($${m.live_price})</text>
      <text x="${pl + 135}" y="${h - 6}" font-size="10.5" fill="#3b82f6">-- 50-DMA ($${m.technicals.sma50})</text>
      <text x="${pl + 275}" y="${h - 6}" font-size="10.5" fill="#f59e0b">-- 200-DMA ($${m.technicals.sma200})</text>
    </svg>`;
}

function renderAcfMCChart(m) {
  const box = document.getElementById("acfMcChart");
  const bins = m.monte_carlo.bins || [];
  if (!bins.length) return;
  const w = 560, h = 210, pl = 40, pr = 12, pt = 14, pb = 28;
  const pw = w - pl - pr, ph = h - pt - pb;
  const maxC = Math.max(...bins.map((b) => b.count), 1);
  const cw = pw / bins.length;
  let svg = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}">`;
  for (let k = 0; k <= 4; k++) {
    const c = (k / 4) * maxC;
    const yy = pt + ph - (c / maxC) * ph;
    svg += `<line x1="${pl}" y1="${yy.toFixed(1)}" x2="${pl + pw}" y2="${yy.toFixed(1)}" stroke="rgba(148,163,184,0.12)" stroke-width="1"/>`;
    svg += `<text x="${pl - 5}" y="${(yy + 3).toFixed(1)}" text-anchor="end" font-size="10" fill="#8b9bb4">${c.toFixed(0)}</text>`;
  }
  bins.forEach((b, i) => {
    const bw = cw * 0.82;
    const bx = pl + i * cw + (cw - bw) / 2;
    const bh = (b.count / maxC) * ph;
    const by = pt + ph - bh;
    const col = b.to >= m.live_price ? "#10b981" : "#f43f5e";
    svg += `<rect x="${bx.toFixed(1)}" y="${by.toFixed(1)}" width="${bw.toFixed(1)}" height="${bh.toFixed(1)}" rx="2" fill="${col}"/>`;
    if (i % 2 === 0 || i === bins.length - 1) {
      svg += `<text x="${(bx + bw / 2).toFixed(1)}" y="${pt + ph + 14}" text-anchor="middle" font-size="9.5" fill="#8b9bb4">$${b.to.toFixed(0)}</text>`;
    }
  });
  svg += `</svg>`;
  box.innerHTML = svg;
  document.getElementById("acfMcStats").textContent = `Mean FV: ${fmtMoney(m.monte_carlo.mean)} | 5th–95th Pct: ${fmtMoney(m.monte_carlo.p5)} – ${fmtMoney(m.monte_carlo.p95)} | Green >= ${fmtMoney(m.live_price)}`;
}

function renderAcfAnalysis(payload) {
  const m = payload.main;
  const p = payload.peer;
  document.getElementById("acfSourceTag").textContent = m.source;
  document.getElementById("acfCompanyTitle").textContent = `${m.symbol} — ${m.name}`;
  const badge = document.getElementById("acfSignalBadge");
  badge.textContent = m.signal;
  badge.className = "badge " + acfSignalClass(m.signal);
  document.getElementById("acfTotalScore").textContent = m.score.toFixed(1);
  const ringArc = document.getElementById("acfRingArc");
  if (ringArc) {
    const pct = Math.max(0, Math.min(100, Number(m.score) || 0));
    const circ = 163.36;
    ringArc.setAttribute("stroke-dashoffset", (circ * (1 - pct / 100)).toFixed(2));
    ringArc.setAttribute("stroke", pct >= 70 ? "#10b981" : pct >= 50 ? "#f59e0b" : "#f43f5e");
  }
  document.getElementById("acfActionSummary").textContent = m.action_summary;

  document.getElementById("acfKpiPrice").textContent = fmtMoney(m.live_price);
  document.getElementById("acfKpiFV").textContent = fmtMoney(m.valuation.blended_fv);
  const up = document.getElementById("acfKpiUpside");
  up.textContent = fmtAcfPct(m.valuation.upside, true);
  up.className = "m-val " + (m.valuation.upside >= 0.08 ? "text-emerald" : m.valuation.upside >= 0 ? "text-amber" : "text-rose");
  document.getElementById("acfKpiMCProb").textContent = fmtAcfPct(m.monte_carlo.prob_undervalued);
  document.getElementById("acfKpiWacc").textContent = fmtAcfPct(m.lo3.wacc);
  const tsr = document.getElementById("acfKpiTSR");
  tsr.textContent = fmtAcfPct(m.lo1.tsr_cagr, true);
  tsr.className = "m-val " + (m.lo1.tsr_cagr >= m.lo3.re ? "text-emerald" : "text-amber");

  document.getElementById("acfTpTrend").textContent = m.technicals.trend_state;
  document.getElementById("acfTpMAs").textContent = `${fmtMoney(m.technicals.sma50)} / ${fmtMoney(m.technicals.sma200)}`;
  document.getElementById("acfTpRsi").textContent = `${m.technicals.rsi14} / ${fmtAcfPct(m.technicals.drawdown_52w, true)}`;
  document.getElementById("acfTpSize").textContent = `${m.trade_plan.position_size_pct}% max equity`;
  document.getElementById("acfTpStop").textContent = fmtMoney(m.trade_plan.stop_loss);
  document.getElementById("acfTpTarget").textContent = fmtMoney(m.trade_plan.target_exit);
  document.getElementById("acfTpRR").textContent = `${m.trade_plan.risk_reward}x`;

  const stopP = Number(m.trade_plan.stop_loss) || 0;
  const targetP = Number(m.trade_plan.target_exit) || 0;
  const nowP = Number(m.live_price) || 0;
  document.getElementById("acfLadderStop").textContent = `Stop ${fmtMoney(stopP)}`;
  document.getElementById("acfLadderNow").textContent = `Now ${fmtMoney(nowP)}`;
  document.getElementById("acfLadderTarget").textContent = `Target ${fmtMoney(targetP)}`;
  const ladderPin = document.getElementById("acfLadderPin");
  if (ladderPin && targetP > stopP) {
    const pos = Math.max(4, Math.min(96, ((nowP - stopP) / (targetP - stopP)) * 100));
    ladderPin.style.left = `${pos.toFixed(1)}%`;
  }

  const pillarDefs = [
    ["1. Capital Allocation & Shareholder TSR (W1–W2)", m.pillars.quality_value, 20, "c1"],
    ["2. Working Capital Velocity & Liquidity (W3–W4)", m.pillars.working_capital, 20, "c2"],
    ["3. Solvency & Financial Risk Guardrail (W5, W7–W8)", m.pillars.solvency_risk, 20, "c3"],
    ["4. Blended DCF/DDM/Multiple + Monte Carlo (W6)", m.pillars.valuation_mc, 25, "c4"],
    ["5. Long-Only Technical Entry Trend", m.pillars.technical_trend, 15, "c5"],
  ];
  document.getElementById("acfPillarsContainer").innerHTML = pillarDefs
    .map(([lbl, val, mx, cls]) => `
      <div>
        <div style="display:flex;justify-content:space-between;font-size:12px;"><span>${lbl}</span><strong class="mono">${val} / ${mx}</strong></div>
        <div class="bar-bg"><div class="bar-fill ${cls}" style="width:${Math.min(100, (val / mx) * 100)}%"></div></div>
      </div>`)
    .join("");

  document.getElementById("acfDdmAlert").textContent = m.valuation.ddm_note;
  document.getElementById("acfValDCF").textContent = fmtMoney(m.valuation.dcf_per_share);
  document.getElementById("acfWDCF").textContent = `Weight: ${(m.valuation.weights.dcf * 100).toFixed(0)}% (g=${fmtAcfPct(m.valuation.g_fcf)})`;
  document.getElementById("acfValDDM").textContent = m.valuation.ddm_per_share != null ? fmtMoney(m.valuation.ddm_per_share) : "Bypassed";
  document.getElementById("acfWDDM").textContent = `Weight: ${(m.valuation.weights.ddm * 100).toFixed(0)}%`;
  document.getElementById("acfValMult").textContent = fmtMoney(m.valuation.mult_per_share);
  document.getElementById("acfWMult").textContent = `Weight: ${(m.valuation.weights.multiples * 100).toFixed(0)}% (${m.valuation.curr_ev_ebitda}x → ${m.valuation.fair_ev_ebitda.toFixed(1)}x)`;

  const gBase = m.valuation.g_fcf * 100;
  const wBase = Math.max(m.lo3.wacc, 0.07) * 100;
  const gHdrs = [`g = ${(gBase - 3).toFixed(1)}%`, `Base (${gBase.toFixed(1)}%)`, `g = ${(gBase + 3).toFixed(1)}%`];
  const wHdrs = [`WACC ${(wBase - 1.5).toFixed(1)}%`, `Base (${wBase.toFixed(1)}%)`, `WACC ${(wBase + 1.5).toFixed(1)}%`];
  let sHtml = `<thead><tr><th>FCF Growth \\ WACC</th>${wHdrs.map((x) => `<th class="num">${x}</th>`).join("")}</tr></thead><tbody>`;
  m.valuation.sens_matrix.forEach((row, ri) => {
    sHtml += `<tr><th>${gHdrs[ri]}</th>${row
      .map((val) => {
        const cls = val > m.live_price * 1.1 ? "text-emerald" : val >= m.live_price ? "text-amber" : "text-rose";
        return `<td class="num ${cls}"><strong>${fmtMoney(val)}</strong></td>`;
      })
      .join("")}</tr>`;
  });
  sHtml += "</tbody>";
  document.getElementById("acfSensTable").innerHTML = sHtml;

  renderAcfPriceChart(m);
  renderAcfMCChart(m);

  const pTag = p ? ` vs ${p.symbol}` : "";
  const row = (lbl, v1, v2 = null) => `<div class="factor-row"><span>${lbl}</span><strong class="mono">${v1}${v2 != null ? ` <span class="muted">(${v2})</span>` : ""}</strong></div>`;
  document.getElementById("acfModuleDetails").innerHTML = `
    <div class="factor-card">
      <h3>LO1 · Capital Allocation &amp; Value${pTag}</h3>
      ${row("Revenue 5-Yr CAGR", fmtAcfPct(m.lo1.rev_cagr), p ? fmtAcfPct(p.lo1.rev_cagr) : null)}
      ${row("EPS 5-Yr CAGR", fmtAcfPct(m.lo1.eps_cagr), p ? fmtAcfPct(p.lo1.eps_cagr) : null)}
      ${row("5-Yr TSR CAGR", fmtAcfPct(m.lo1.tsr_cagr), p ? fmtAcfPct(p.lo1.tsr_cagr) : null)}
      ${row("CapEx / OCF (5y Avg)", fmtAcfPct(m.lo1.capex_ocf_5y), p ? fmtAcfPct(p.lo1.capex_ocf_5y) : null)}
      ${row("Acq / Assets (5y Avg)", fmtAcfPct(m.lo1.acq_assets_5y), p ? fmtAcfPct(p.lo1.acq_assets_5y) : null)}
      ${row("Payout / FCF (5y)", fmtAcfPct(m.lo1.payout_fcf_5y), p ? fmtAcfPct(p.lo1.payout_fcf_5y) : null)}
      ${row("Total Shareholder Yield", fmtAcfPct(m.lo1.shareholder_yield), p ? fmtAcfPct(p.lo1.shareholder_yield) : null)}
    </div>
    <div class="factor-card">
      <h3>LO2 · Working Capital &amp; Stress Test${pTag}</h3>
      ${row("DIO / DSO / DPO (d)", `${m.lo2.dio} / ${m.lo2.dso} / ${m.lo2.dpo}`, p ? `${p.lo2.dio}/${p.lo2.dso}/${p.lo2.dpo}` : null)}
      ${row("Cash Conversion Cycle", `${m.lo2.ccc} d`, p ? `${p.lo2.ccc} d` : null)}
      ${row("Current / Quick Ratio", `${m.lo2.current_ratio}x / ${m.lo2.quick_ratio}x`, p ? `${p.lo2.current_ratio}x / ${p.lo2.quick_ratio}x` : null)}
      ${row("Net Working Capital", fmtMM(m.lo2.nwc), p ? fmtMM(p.lo2.nwc) : null)}
      ${row("15% CCC Cash Release", fmtMM(m.lo2.ccc_15_cash_release), p ? fmtMM(p.lo2.ccc_15_cash_release) : null)}
      ${row("Recession Stress Extra WC", fmtMM(m.lo2.stress_wc_needed), p ? fmtMM(p.lo2.stress_wc_needed) : null)}
    </div>
    <div class="factor-card">
      <h3>LO3 · Risk, WACC &amp; Debt Capacity${pTag}</h3>
      ${row(`Regression Beta (${m.lo3.bench_label})`, m.lo3.beta_l, p ? p.lo3.beta_l : null)}
      ${row("Unlevered Beta / Vol", `${m.lo3.beta_u} / ${fmtAcfPct(m.lo3.vol_ann)}`, p ? `${p.lo3.beta_u} / ${fmtAcfPct(p.lo3.vol_ann)}` : null)}
      ${row("CAPM Cost of Equity (Re)", fmtAcfPct(m.lo3.re), p ? fmtAcfPct(p.lo3.re) : null)}
      ${row("After-Tax Cost of Debt", fmtAcfPct(m.lo3.rd_after), p ? fmtAcfPct(p.lo3.rd_after) : null)}
      ${row("WACC", fmtAcfPct(m.lo3.wacc), p ? fmtAcfPct(p.lo3.wacc) : null)}
      ${row("TSR − CAPM Re Spread", fmtAcfPct(m.lo3.tsr_vs_re, true), p ? fmtAcfPct(p.lo3.tsr_vs_re, true) : null)}
      ${row("Book D/E / Net Debt/EBITDA", `${m.lo3.book_de}x / ${m.lo3.nd_ebitda}x`, p ? `${p.lo3.book_de}x / ${p.lo3.nd_ebitda}x` : null)}
      ${row("Interest Cov / 3x Headroom", `${m.lo3.int_cov}x / ${fmtMM(m.lo3.debt_headroom_3x)}`, p ? `${p.lo3.int_cov}x` : null)}
    </div>`;

  const st = m.statements;
  const stRows = [
    ["Revenue ($mm)", st.revenue, fmtMM],
    ["EBIT ($mm)", st.ebit, fmtMM],
    ["Net Income ($mm)", st.net_income, fmtMM],
    ["Free Cash Flow ($mm)", st.fcf, fmtMM],
    ["Cash & ST Investments ($mm)", st.cash_st, fmtMM],
    ["Total Debt ($mm)", st.total_debt, fmtMM],
    ["Dividend Per Share ($)", st.dps, fmtMoney],
  ];
  document.getElementById("acfStmtTable").innerHTML = `
    <thead><tr><th>Line Item</th>${st.years.map((y) => `<th class="num">FY ${y}</th>`).join("")}</tr></thead>
    <tbody>${stRows.map(([lbl, arr, fn]) => `<tr><td>${lbl}</td>${arr.map((v) => `<td class="num">${fn(v)}</td>`).join("")}</tr>`).join("")}</tbody>`;
}

async function runAcfAnalyze() {
  const sym = document.getElementById("acfSymInput").value.trim().toUpperCase() || "GPI";
  const peer = document.getElementById("acfPeerInput").value.trim().toUpperCase();
  const banner = document.getElementById("acfStatusBanner");
  banner.classList.remove("hidden");
  banner.textContent = `Fetching SEC EDGAR 10-K filings & live prices for ${sym}${peer ? " vs " + peer : ""}...`;
  try {
    const q = new URLSearchParams({ symbol: sym, peer });
    const data = await apiFetch(`/api/acf/analyze?${q.toString()}`);
    renderAcfAnalysis(data);
    banner.classList.add("hidden");
  } catch (err) {
    banner.textContent = `ACF Error: ${err.message}`;
  }
}

async function runAcfBasket() {
  const tickers = document.getElementById("acfBasketInput").value.trim();
  const tbody = document.getElementById("acfBasketBody");
  tbody.innerHTML = `<tr><td colspan="11" class="empty-state">Screening SEC EDGAR 10-K filings & live valuations...</td></tr>`;
  try {
    const data = await apiFetch(`/api/acf/screen?tickers=${encodeURIComponent(tickers)}`);
    const rows = data.results || [];
    tbody.innerHTML = rows
      .map((r) => {
        if (r.error) return `<tr><td class="mono"><strong>${r.symbol}</strong></td><td colspan="10" class="muted">${r.error}</td></tr>`;
        const upCls = r.upside >= 0.08 ? "text-emerald" : r.upside >= 0 ? "text-amber" : "text-rose";
        const ddmTxt = r.ddm_active ? `Active (${(r.ddm_weight * 100).toFixed(0)}%)` : "Bypassed";
        return `
          <tr data-acf-sym="${r.symbol}">
            <td><strong class="mono">${r.symbol}</strong> <div class="company-sub">${r.name}</div></td>
            <td class="num">${fmtMoney(r.price)}</td>
            <td class="num">${fmtMoney(r.fair_value)}</td>
            <td class="num ${upCls}">${fmtAcfPct(r.upside, true)}</td>
            <td class="num">${fmtAcfPct(r.mc_prob)}</td>
            <td>${ddmTxt}</td>
            <td class="num">${r.ccc}</td>
            <td class="num">${r.nd_ebitda}x</td>
            <td class="num">${fmtAcfPct(r.tsr_cagr, true)}</td>
            <td class="num"><strong>${r.score}</strong></td>
            <td><span class="badge ${acfSignalClass(r.signal)}">${r.signal}</span></td>
          </tr>`;
      })
      .join("");
    tbody.querySelectorAll("tr[data-acf-sym]").forEach((tr) => {
      tr.addEventListener("click", () => {
        document.getElementById("acfSymInput").value = tr.dataset.acfSym;
        state.acfLoadedOnce = true;
        switchTab("acf");
        runAcfAnalyze();
      });
    });
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state text-rose">${err.message}</td></tr>`;
  }
}

document.getElementById("btnRunAcfAnalyze").addEventListener("click", runAcfAnalyze);
document.getElementById("btnRunAcfBasket").addEventListener("click", runAcfBasket);

// History Database + Monthly Auto-Investing Strategy Report
async function loadHistory() {
  const status = document.getElementById("historyStatusFilter").value;
  const tradedFilter = document.getElementById("historyTradedFilter")?.value || "ALL";
  const monthSel = document.getElementById("historyMonthSelect")?.value || "";
  const ticker = document.getElementById("historySearch").value.trim();
  const onlyTaken = document.getElementById("historyOnlyTaken").checked;
  const q = new URLSearchParams({ status, traded_filter: tradedFilter, only_taken: onlyTaken });
  if (monthSel) q.set("month", monthSel);
  if (ticker) q.set("ticker", ticker);

  const data = await apiFetch(`/api/history?${q.toString()}`);
  state.history = data.records || [];
  if (data.monthly_report) renderMonthlyReportCard(data.monthly_report);
  renderHistoryTable();
}

function renderMonthlyReportCard(rep) {
  if (!rep) return;
  const selEl = document.getElementById("historyMonthSelect");
  const months = rep.available_months || [];
  if (selEl) {
    const curVal = rep.selected_month || "ALL";
    selEl.innerHTML = `<option value="ALL" ${curVal === "ALL" ? "selected" : ""}>All Months (Cumulative)</option>` +
      months.map((m) => `<option value="${escHtml(m)}" ${curVal === m ? "selected" : ""}>Month: ${escHtml(m)}</option>`).join("");
  }
  const expLink = document.getElementById("btnExportMonthlyReport");
  if (expLink) {
    expLink.href = `/api/history/monthly-report/export?month=${encodeURIComponent(rep.selected_month || "ALL")}`;
  }

  const h = rep.headline || {};
  const topBadge = document.getElementById("histRepTopStratBadge");
  if (topBadge) {
    const sSign = (h.top_strategy_pnl || 0) >= 0 ? "+" : "-";
    topBadge.textContent = `Winner: ${h.top_strategy || "None"} (${sSign}$${Math.abs(h.top_strategy_pnl || 0).toFixed(2)})`;
  }
  const hl = document.getElementById("histRepHeadline");
  if (hl) {
    const pSign = (h.bot_pnl || 0) >= 0 ? "+" : "-";
    hl.textContent = `${rep.selected_month === "ALL" ? "All Months" : rep.selected_month} · Auto Bot ${pSign}$${Math.abs(h.bot_pnl || 0).toFixed(2)} (${h.bot_growth_pct >= 0 ? "+" : ""}${h.bot_growth_pct}%) · Best Strategy: ${h.top_strategy}`;
  }

  const kpiEl = document.getElementById("histRepKpiRow");
  if (kpiEl) {
    const fmtDollar = (v) => `${v >= 0 ? "+" : "-"}$${Math.abs(v || 0).toFixed(2)}`;
    const uAvg = h.untraded_pass_avg_pre_pct != null ? `${h.untraded_pass_avg_pre_pct >= 0 ? "+" : ""}${h.untraded_pass_avg_pre_pct}% pre-earn` : "Evaluating";
    kpiEl.innerHTML = `
      <div class="kpi-box"><div class="kpi-top"><span>Auto Bot Monthly P&amp;L</span></div><div class="kpi-mid"><span class="kpi-num ${h.bot_pnl >= 0 ? "text-emerald" : "text-rose"}">${fmtDollar(h.bot_pnl)}</span><span class="delta-pill ${h.bot_growth_pct >= 0 ? "pos" : "neg"}">${h.bot_growth_pct >= 0 ? "+" : ""}${h.bot_growth_pct}%</span></div><div class="kpi-sub">You: ${fmtDollar(h.user_pnl)} · Macro: ${fmtDollar(h.suggested_pnl)}</div></div>
      <div class="kpi-box"><div class="kpi-top"><span>Setups Traded vs Archived</span></div><div class="kpi-mid"><span class="kpi-num">${h.traded_setups || 0}</span><span class="delta-pill blue">of ${h.total_setups_archived || 0} archived</span></div><div class="kpi-sub">${h.total_trades || 0} total orders in period</div></div>
      <div class="kpi-box"><div class="kpi-top"><span>Skipped / Untraded PASS</span></div><div class="kpi-mid"><span class="kpi-num">${h.untraded_pass_setups || 0}</span><span class="delta-pill">${uAvg}</span></div><div class="kpi-sub">${h.untraded_pass_win_rate != null ? `${h.untraded_pass_win_rate}% skipped pre-earn wins` : "Tracks missed PASS setups"}</div></div>
      <div class="kpi-box"><div class="kpi-top"><span>#1 Strategy This Period</span></div><div class="kpi-mid"><span class="kpi-num" style="font-size:17px;">${escHtml(h.top_strategy || "—")}</span></div><div class="kpi-sub">Earned ${fmtDollar(h.top_strategy_pnl)}</div></div>
    `;
  }

  const tlEl = document.getElementById("histMonthlyTimeline");
  const timeline = rep.monthly_timeline || [];
  if (tlEl) {
    tlEl.innerHTML = timeline.length
      ? `<div class="hist-month-strip">${timeline
          .map((m) => `
            <div class="hist-month-chip ${rep.selected_month === m.month ? "active" : ""}" data-pickmonth="${escHtml(m.month)}">
              <div style="display:flex;justify-content:space-between;align-items:center;font-size:11px;margin-bottom:3px;">
                <strong style="color:#fff;">${escHtml(m.label)}</strong>
                <span class="mono ${m.bot_pnl >= 0 ? "text-emerald" : "text-rose"}"><strong>${m.bot_growth_pct >= 0 ? "+" : ""}${m.bot_growth_pct}%</strong></span>
              </div>
              <div class="mono" style="font-size:12.5px;color:${m.bot_pnl >= 0 ? "#6ee7b7" : "#fda4af"};font-weight:700;">Bot ${m.bot_pnl >= 0 ? "+" : "-"}$${Math.abs(m.bot_pnl).toFixed(2)}</div>
              <div class="muted" style="font-size:10.5px;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">Top: ${escHtml(m.top_strategy)}</div>
            </div>`)
          .join("")}</div>`
      : "";
    tlEl.querySelectorAll(".hist-month-chip[data-pickmonth]").forEach((ch) => {
      ch.addEventListener("click", () => {
        const sEl = document.getElementById("historyMonthSelect");
        if (sEl) sEl.value = ch.dataset.pickmonth;
        loadHistory();
      });
    });
  }

  const lbBody = document.getElementById("histStratLeaderboardBody");
  const rows = rep.strategy_leaderboard || [];
  if (lbBody) {
    lbBody.innerHTML = !rows.length
      ? `<tr><td colspan="9" class="empty-state">No executed trades recorded in this period yet.</td></tr>`
      : rows
          .map((s) => {
            const vCls = s.verdict === "Strong Edge" ? "badge-pass" : s.verdict === "Profitable" ? "badge-buy" : s.verdict === "Needs Review" ? "badge-fail" : "badge-tbd";
            return `
              <tr>
                <td><strong style="color:#fff;">${escHtml(s.strategy_name)}</strong></td>
                <td class="num">${s.trades_count} <span class="muted">(${s.open_count} open)</span></td>
                <td class="num">${s.wins}W / ${s.losses}L</td>
                <td class="num"><strong>${s.win_rate_pct != null ? `${s.win_rate_pct}%` : "Pending"}</strong></td>
                <td class="num ${s.total_pnl >= 0 ? "text-emerald" : "text-rose"}"><strong>${s.total_pnl >= 0 ? "+" : "-"}$${Math.abs(s.total_pnl).toFixed(2)}</strong></td>
                <td class="num ${s.return_on_allocated_pct >= 0 ? "text-emerald" : "text-rose"}">${s.return_on_allocated_pct >= 0 ? "+" : ""}${s.return_on_allocated_pct}%</td>
                <td class="num">${s.profit_factor != null ? s.profit_factor : "—"}</td>
                <td class="num mono">${escHtml(s.best_ticker || "—")} <span class="${s.best_ticker_pnl >= 0 ? "text-emerald" : "text-rose"}">(${s.best_ticker_pnl >= 0 ? "+" : "-"}$${Math.abs(s.best_ticker_pnl || 0).toFixed(0)})</span></td>
                <td><span class="badge ${vCls}">${escHtml(s.verdict)}</span></td>
              </tr>`;
          })
          .join("");
  }
}

function renderHistoryTable() {
  const tbody = document.getElementById("historyTableBody");
  if (!state.history.length) {
    tbody.innerHTML = `<tr><td colspan="13" class="empty-state">No archived records match current filters.</td></tr>`;
    return;
  }
  tbody.innerHTML = state.history
    .map((r) => {
      const traded = Boolean(r.was_traded);
      const roleBadges = (r.traded_by || [])
        .map((lbl) => {
          const cls = lbl.includes("BOT") ? "badge-trader-agent" : lbl.includes("MACRO") ? "badge-trader-suggested" : lbl.includes("YOU") ? "badge-trader-you" : "badge-tbd";
          return `<span class="badge ${cls}" style="font-size:10px;">${escHtml(lbl)}</span>`;
        })
        .join(" ");
      const pnlCell = r.trade_pnl_usd != null
        ? `<strong class="${r.trade_pnl_usd >= 0 ? "text-emerald" : "text-rose"}">${r.trade_pnl_usd >= 0 ? "+" : "-"}$${Math.abs(r.trade_pnl_usd).toFixed(2)}</strong>`
        : `<span class="muted">—</span>`;
      const rowStatusTip = escHtml(r.skip_reason || "");
      return `
      <tr>
        <td class="mono">${r.scan_date}<div class="muted" style="font-size:10.5px;">E ${r.earnings_date}</div></td>
        <td>${timingBadge(r.report_timing)}</td>
        <td><strong class="mono">${escHtml(r.ticker)}</strong> <span class="exch-tag">${escHtml(r.exchange || "US")}</span></td>
        <td>${statusBadge(r.strategy_status, r.strategy_score, r.strategy_max_score)}</td>
        <td title="${rowStatusTip}">
          <div style="display:flex;gap:4px;flex-wrap:wrap;align-items:center;">${roleBadges}</div>
          <div class="muted" style="font-size:10px;max-width:190px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${rowStatusTip}</div>
        </td>
        <td class="num">${pnlCell}</td>
        <td class="num">${fmtPrice(r.price_at_scan)}</td>
        <td class="num muted">${fmtNum(r.rsi, 0)} / ${fmtNum(r.adx, 0)}</td>
        <td><span class="badge ${r.rel_vol_label === "GOOD" ? "badge-pass" : "badge-fail"}">${r.rel_vol_label || "—"}</span></td>
        <td class="num ${pctClass(r.pre_earnings_return_pct)}">${fmtPct(r.pre_earnings_return_pct)}</td>
        <td class="num ${pctClass(r.post_1d_return_pct)}">${fmtPct(r.post_1d_return_pct)}</td>
        <td class="num ${pctClass(r.post_5d_return_pct)}">${fmtPct(r.post_5d_return_pct)}</td>
        <td>
          <div style="display:flex;gap:4px;">
            <button class="ctrl-btn btn-journal" data-id="${r.id}" style="padding:4px 8px;font-size:11px;">${traded ? "Edit" : "Log"}</button>
            <button class="ctrl-btn" onclick="window.openInTvTerminal?.('${escHtml(r.ticker)}')" style="padding:4px 7px;font-size:11px;" title="Open in Chart Terminal PRO">Chart</button>
          </div>
        </td>
      </tr>`;
    })
    .join("");
  tbody.querySelectorAll(".btn-journal").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const rec = state.history.find((x) => String(x.id) === btn.dataset.id);
      if (rec) openJournalModal(rec);
    });
  });
}

async function refreshOutcomes() {
  showToast("Refreshing realized pre-earnings & post-earnings returns...");
  try {
    const res = await apiFetch("/api/history/refresh-outcomes", { method: "POST" });
    showToast(`Updated outcomes for ${res.updated}/${res.checked} records`);
    if (state.activeTab === "history") loadHistory();
    if (state.activeTab === "analytics") {
      state.analytics = res.analytics;
      renderAnalytics();
    }
  } catch (err) {
    showToast(`Outcome refresh failed: ${err.message}`);
  }
}

document.getElementById("btnRefreshOutcomes").addEventListener("click", refreshOutcomes);
document.getElementById("btnRefreshOutcomesAnalytics").addEventListener("click", refreshOutcomes);

async function loadAnalytics() {
  state.analytics = await apiFetch("/api/analytics");
  renderAnalytics();
}

function renderAnalytics() {
  const a = state.analytics;
  if (!a) return;
  const pre = a.overall_pre_earnings || {};
  const post1 = a.overall_post_1d || {};
  const post5 = a.overall_post_5d || {};

  document.getElementById("analyticsSummaryCards").innerHTML = `
    <div class="kpi-box"><div class="kpi-top"><span>Archived Setups</span></div><div class="kpi-mid"><span class="kpi-num">${a.total_records}</span></div><div class="kpi-sub">${a.evaluated_pre_earnings_count} evaluated</div></div>
    <div class="kpi-box"><div class="kpi-top"><span>Pre-Earnings Win Rate</span></div><div class="kpi-mid"><span class="kpi-num ${pctClass(pre.avg_return)}">${pre.win_rate != null ? `${pre.win_rate}%` : "—"}</span><span class="delta-pill blue">${fmtPct(pre.avg_return)}</span></div><div class="kpi-sub">Scan → Pre-report close</div></div>
    <div class="kpi-box"><div class="kpi-top"><span>Post-1D Win Rate</span></div><div class="kpi-mid"><span class="kpi-num ${pctClass(post1.avg_return)}">${post1.win_rate != null ? `${post1.win_rate}%` : "—"}</span><span class="delta-pill blue">${fmtPct(post1.avg_return)}</span></div><div class="kpi-sub">+1 trading day</div></div>
    <div class="kpi-box"><div class="kpi-top"><span>Post-5D Win Rate</span></div><div class="kpi-mid"><span class="kpi-num ${pctClass(post5.avg_return)}">${post5.win_rate != null ? `${post5.win_rate}%` : "—"}</span><span class="delta-pill blue">${fmtPct(post5.avg_return)}</span></div><div class="kpi-sub">+5 trading days</div></div>
  `;

  document.getElementById("analyticsFactorGrid").innerHTML = Object.entries(a.factors || {})
    .map(([grp, buckets]) => `
      <div class="factor-card">
        <h3>${grp}</h3>
        ${Object.entries(buckets)
          .map(([name, st]) => `
            <div class="factor-row">
              <div style="min-width:130px;"><strong>${name}</strong> <span class="muted">(${st.evaluated}/${st.count})</span></div>
              <div class="factor-bar-wrap"><div class="factor-bar-fill" style="width:${st.win_rate != null ? Math.min(100, st.win_rate) : 0}%"></div></div>
              <div class="mono">Win: <strong>${st.win_rate != null ? `${st.win_rate}%` : "—"}</strong> <span class="${pctClass(st.avg_return)}" style="margin-left:8px;">${fmtPct(st.avg_return)}</span></div>
            </div>`)
          .join("")}
      </div>`)
    .join("");

  const renderExtreme = (title, items) => `
    <div class="factor-card">
      <h3>${title}</h3>
      ${
        items.length
          ? items.map((r) => `<div class="factor-row"><div><strong class="mono">${r.ticker}</strong> <span class="muted">${r.earnings_date}</span></div><div class="mono ${pctClass(r.pre_earnings_return_pct)}">${fmtPct(r.pre_earnings_return_pct)}</div></div>`).join("")
          : `<div class="muted" style="padding:12px 0;">No completed outcomes yet. Click "Update Realized Outcomes" after earnings dates pass.</div>`
      }
    </div>`;
  document.getElementById("analyticsExtremesGrid").innerHTML =
    renderExtreme("Top Pre-Earnings Winners", a.top_winners || []) +
    renderExtreme("Biggest Pre-Earnings Losers", a.top_losers || []);
}

// Settings & Journal Modals
async function openSettingsModal() {
  const s = await apiFetch("/api/settings");
  state.settings = s;
  fillSettingsForm(s);
  document.getElementById("settingsModalBackdrop").classList.remove("hidden");
}

function fillSettingsForm(s) {
  const form = document.getElementById("settingsForm");
  for (const [k, v] of Object.entries(s)) {
    const el = form.elements.namedItem(k);
    if (!el) continue;
    if (el.type === "checkbox") el.checked = Boolean(v);
    else el.value = v;
  }
}

document.querySelectorAll("[data-preset]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const p = PRESETS[btn.dataset.preset];
    if (p) fillSettingsForm(p);
  });
});

document.getElementById("settingsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = { ...state.settings };
  for (const el of e.target.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") payload[el.name] = el.checked;
    else if (el.type === "number") payload[el.name] = Number(el.value);
    else payload[el.name] = el.value;
  }
  const res = await apiFetch("/api/settings", { method: "POST", body: JSON.stringify(payload) });
  state.settings = res.settings;
  if (res.reevaluated_stocks?.length) {
    state.stocks = res.reevaluated_stocks;
    renderAllDashViews();
  }
  document.getElementById("settingsModalBackdrop").classList.add("hidden");
  showToast("Strategy rules & alert settings saved!");
});

document.getElementById("btnTestPushAlert")?.addEventListener("click", async () => {
  const form = document.getElementById("settingsForm");
  const payload = { ...state.settings };
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") payload[el.name] = el.checked;
    else if (el.type === "number") payload[el.name] = Number(el.value);
    else payload[el.name] = el.value;
  }
  try {
    await apiFetch("/api/settings", { method: "POST", body: JSON.stringify(payload) });
    const res = await apiFetch("/api/alerts/test", { method: "POST" });
    showToast(res.sent ? "Test push alert delivered!" : `Alert check: ${res.reason}`);
  } catch (err) {
    showToast(`Alert test failed: ${err.message}`);
  }
});

function openJournalModal(rec) {
  const form = document.getElementById("journalForm");
  form.elements.record_id.value = rec.id;
  form.elements.user_taken.checked = Boolean(rec.user_taken);
  form.elements.user_entry_price.value = rec.user_entry_price ?? "";
  form.elements.user_exit_price.value = rec.user_exit_price ?? "";
  form.elements.user_notes.value = rec.user_notes ?? "";
  document.getElementById("journalModalTitle").textContent = `Trade Journal — ${rec.ticker}`;
  document.getElementById("journalModalSub").textContent = `Earnings ${rec.earnings_date} (${rec.report_timing}) · Scan ${fmtPrice(rec.price_at_scan)}`;
  document.getElementById("journalModalBackdrop").classList.remove("hidden");
}

document.getElementById("journalForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  await apiFetch(`/api/history/${f.elements.record_id.value}/journal`, {
    method: "PATCH",
    body: JSON.stringify({
      user_taken: f.elements.user_taken.checked,
      user_entry_price: f.elements.user_entry_price.value ? Number(f.elements.user_entry_price.value) : null,
      user_exit_price: f.elements.user_exit_price.value ? Number(f.elements.user_exit_price.value) : null,
      user_notes: f.elements.user_notes.value,
    }),
  });
  document.getElementById("journalModalBackdrop").classList.add("hidden");
  showToast("Journal saved");
  loadHistory();
});

// Controls & Bindings
document.getElementById("btnOpenSettings").addEventListener("click", openSettingsModal);
document.getElementById("btnDashFilters").addEventListener("click", openSettingsModal);
document.getElementById("sideBtnRules").addEventListener("click", openSettingsModal);
document.getElementById("btnCloseSettings").addEventListener("click", () => document.getElementById("settingsModalBackdrop").classList.add("hidden"));
document.getElementById("btnCancelSettings").addEventListener("click", () => document.getElementById("settingsModalBackdrop").classList.add("hidden"));
document.getElementById("btnCloseJournal").addEventListener("click", () => document.getElementById("journalModalBackdrop").classList.add("hidden"));
document.getElementById("btnCancelJournal").addEventListener("click", () => document.getElementById("journalModalBackdrop").classList.add("hidden"));

document.getElementById("btnGaugeDetails").addEventListener("click", () => switchTab("analytics"));
document.getElementById("btnBellAlerts").addEventListener("click", () => switchTab("scanner"));

document.getElementById("dashWindowSelect").addEventListener("change", (e) => {
  state.dashWindow = e.target.value;
  const lblMap = { "0-1": "Today & 1D After", "1": "Next Trading Day (+1D)", "0": "Today Only (NY)", "all": "5–7 Trading Days" };
  const subMap = { "0-1": "Today & +1D filtered", "1": "Next trading day (+1D) filtered", "0": "Today Only (NY) filtered", "all": "5–7 Day window filtered" };
  document.getElementById("dateWindowLabel").textContent = lblMap[state.dashWindow] || "Today & 1D After";
  const subEl = document.getElementById("bentoWindowSub");
  if (subEl) subEl.textContent = subMap[state.dashWindow] || "Today & +1D filtered";
  updateDashboardMetrics();
  renderDashTable();
});

function bindPillGroup(id, attr, key, cb) {
  const el = document.getElementById(id);
  if (!el) return;
  el.querySelectorAll(".pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      el.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state[key] = btn.dataset[attr];
      cb();
    });
  });
}

bindPillGroup("timingFilterPills", "timing", "dashTiming", renderDashTable);
bindPillGroup("leadFilterPills", "lead", "leadFilter", renderScannerTable);
bindPillGroup("statusFilterPills", "status", "statusFilter", renderScannerTable);
bindPillGroup("scannerTimingPills", "timing", "scannerTiming", renderScannerTable);

document.getElementById("globalSearchInput").addEventListener("input", (e) => {
  state.searchQuery = e.target.value.trim();
  renderDashTable();
  renderScannerTable();
});

// Global Spotlight Command Palette (Cmd+K / Ctrl+K)
function openCmdPalette(seedQuery = "") {
  const bd = document.getElementById("cmdPaletteBackdrop");
  const inp = document.getElementById("cmdPaletteInput");
  if (!bd || !inp) return;
  bd.classList.remove("hidden");
  inp.value = seedQuery;
  renderCmdPaletteResults(seedQuery);
  inp.focus();
}

function renderCmdPaletteResults(qRaw) {
  const box = document.getElementById("cmdPaletteResults");
  if (!box) return;
  const q = String(qRaw || "").trim();
  const qUp = q.toUpperCase();
  const symMatch = /^[A-Z]{1,5}$/.test(qUp) ? qUp : null;

  const navItems = [
    { label: "Dashboard · Market Command Deck", tab: "dashboard", badge: "Home" },
    { label: "Chart Terminal PRO (Unlimited TradingView)", tab: "tvchart", badge: "Chart" },
    { label: "History Database & Monthly Report", tab: "history", badge: "Monthly" },
    { label: "Joint Trading Journal (3 Diagrams)", tab: "journal", badge: "Journal" },
    { label: "Test 18K Monthly Challenge Bot ($3K × 6)", tab: "test5k", badge: "$18K" },
    { label: "Today & 1D Scanner (PASS / Ignition)", tab: "scanner", badge: "Scan" },
    { label: "2-Yr Research & Live Backtester", tab: "research", badge: "Study" },
    { label: "ACF 10-K Intrinsic Valuation", tab: "acf", badge: "10-K" },
    { label: "Bullish Ideas Lab (67 Patterns)", tab: "bullish", badge: "67" },
    { label: "Trade Rec Agent (3:1 + Macro)", tab: "recommendations", badge: "Recs" },
  ];

  const rows = [];
  if (symMatch) {
    rows.push(`<button type="button" class="cmd-palette-row" data-cmdsym="${symMatch}" data-cmdaction="tv"><span>Open <strong>${symMatch}</strong> in Chart Terminal PRO</span><span class="badge badge-pass">Chart ↗</span></button>`);
    rows.push(`<button type="button" class="cmd-palette-row" data-cmdsym="${symMatch}" data-cmdaction="acf"><span>Run SEC 10-K Valuation for <strong>${symMatch}</strong></span><span class="badge badge-buy">ACF 10-K</span></button>`);
    rows.push(`<button type="button" class="cmd-palette-row" data-cmdsym="${symMatch}" data-cmdaction="bullish"><span>Analyze <strong>${symMatch}</strong> in Bullish Ideas Lab</span><span class="badge badge-watch">Bullish 67</span></button>`);
  }

  navItems
    .filter((n) => !q || n.label.toLowerCase().includes(q.toLowerCase()))
    .forEach((n) => {
      rows.push(`<button type="button" class="cmd-palette-row" data-cmdtab="${n.tab}"><span>${n.label}</span><span class="badge badge-tbd">${n.badge}</span></button>`);
    });

  box.innerHTML = rows.join("") || `<div class="muted" style="padding:12px;">Type any ticker (e.g. NVDA) or page name...</div>`;
  box.querySelectorAll("button[data-cmdtab]").forEach((b) => {
    b.addEventListener("click", () => {
      document.getElementById("cmdPaletteBackdrop").classList.add("hidden");
      switchTab(b.dataset.cmdtab);
    });
  });
  box.querySelectorAll("button[data-cmdsym]").forEach((b) => {
    b.addEventListener("click", () => {
      const sym = b.dataset.cmdsym;
      const act = b.dataset.cmdaction;
      document.getElementById("cmdPaletteBackdrop").classList.add("hidden");
      if (act === "tv") {
        window.openInTvTerminal?.(sym);
      } else if (act === "acf") {
        const inp = document.getElementById("acfSymInput");
        if (inp) inp.value = sym;
        switchTab("acf");
        document.getElementById("btnAnalyzeAcf")?.click();
      } else {
        const inp = document.getElementById("bullishSymInput");
        if (inp) inp.value = sym;
        switchTab("bullish");
        document.getElementById("btnAnalyzeBullish")?.click();
      }
    });
  });
}

document.getElementById("cmdPaletteInput")?.addEventListener("input", (e) => renderCmdPaletteResults(e.target.value));
document.getElementById("btnCloseCmdPalette")?.addEventListener("click", () => document.getElementById("cmdPaletteBackdrop")?.classList.add("hidden"));
document.getElementById("cmdPaletteBackdrop")?.addEventListener("click", (e) => {
  if (e.target.id === "cmdPaletteBackdrop") e.target.classList.add("hidden");
});
document.querySelector(".global-search .kbd")?.addEventListener("click", () => openCmdPalette(document.getElementById("globalSearchInput")?.value || ""));

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    const bd = document.getElementById("cmdPaletteBackdrop");
    if (bd?.classList.contains("hidden")) openCmdPalette(document.getElementById("globalSearchInput")?.value || "");
    else bd?.classList.add("hidden");
  } else if (e.key === "Escape") {
    document.getElementById("cmdPaletteBackdrop")?.classList.add("hidden");
  }
});

document.querySelectorAll("#dashTable th.sortable").forEach((th) => {
  th.addEventListener("click", () => {
    const f = th.dataset.sort;
    if (state.sortField === f) state.sortAsc = !state.sortAsc;
    else {
      state.sortField = f;
      state.sortAsc = f === "earnings_date" || f === "ticker";
    }
    renderDashTable();
  });
});

document.getElementById("calOnlyPassed").addEventListener("change", renderCalendar);
document.getElementById("historyStatusFilter").addEventListener("change", loadHistory);
document.getElementById("historyTradedFilter")?.addEventListener("change", loadHistory);
document.getElementById("historyMonthSelect")?.addEventListener("change", loadHistory);
document.getElementById("historyOnlyTaken").addEventListener("change", loadHistory);
document.getElementById("historySearch").addEventListener("input", loadHistory);
document.getElementById("btnRunScan").addEventListener("click", () => runScan(true));
document.getElementById("btnRunAgentCycle")?.addEventListener("click", runFullAgentCycle);
window.openStockDrawer = openStockDrawer;

// ==========================================
// BULLISH IDEAS LAB (67 Backtested Strategies & Patterns)
// ==========================================
function bullishVerdictBadge(verdict) {
  if (verdict === "HIGH CONVICTION") return `<span class="badge badge-pass">${verdict}</span>`;
  if (verdict === "BULLISH SETUP") return `<span class="badge badge-watch">${verdict}</span>`;
  if (verdict === "WATCH / FORMING") return `<span class="badge badge-bmo">${verdict}</span>`;
  return `<span class="badge badge-tbd">${verdict || "NO SIGNAL"}</span>`;
}

function renderBullishChart(data) {
  const container = document.getElementById("bullishChartContainer");
  container.innerHTML = "";
  if (state.bullishChartInstance) {
    state.bullishChartInstance.remove();
    state.bullishChartInstance = null;
  }
  const candles = data.candles || [];
  if (!window.LightweightCharts || !candles.length) {
    container.innerHTML = `<div class="empty-state">Chart unavailable</div>`;
    return;
  }
  const chart = LightweightCharts.createChart(container, {
    layout: { background: { color: "#111827" }, textColor: "#94a3b8" },
    grid: { vertLines: { color: "rgba(148,163,184,0.08)" }, horzLines: { color: "rgba(148,163,184,0.08)" } },
    rightPriceScale: { borderColor: "rgba(148,163,184,0.2)" },
    timeScale: {
      borderColor: "rgba(148,163,184,0.2)",
      timeVisible: Boolean(data.intraday),
      secondsVisible: false,
    },
    width: container.clientWidth || 680,
    height: 330,
  });
  state.bullishChartInstance = chart;

  const candleSeries = chart.addCandlestickSeries({
    upColor: "#10b981",
    downColor: "#f43f5e",
    borderVisible: false,
    wickUpColor: "#10b981",
    wickDownColor: "#f43f5e",
  });
  candleSeries.setData(candles);
  if (data.markers && data.markers.length) {
    candleSeries.setMarkers(data.markers);
  }
  if (data.ema20_series?.length) {
    chart.addLineSeries({ color: "#38bdf8", lineWidth: 1.5, title: "EMA 20" }).setData(data.ema20_series);
  }
  if (data.sma50_series?.length) {
    chart.addLineSeries({ color: "#f59e0b", lineWidth: 1.5, title: "SMA 50" }).setData(data.sma50_series);
  }
  if (data.sma200_series?.length) {
    chart.addLineSeries({ color: "#a855f7", lineWidth: 2, title: "SMA 200" }).setData(data.sma200_series);
  }
  chart.timeScale().fitContent();
}

function renderBullishAnalysis(d) {
  const tr = d.trend || {};
  const tp = d.trade_plan || {};
  const top = d.top_signal;

  const vEl = document.getElementById("bullKpiVerdict");
  vEl.innerHTML = bullishVerdictBadge(d.verdict);
  document.getElementById("bullKpiScoreSub").textContent = `Confluence Score: ${d.confluence_score}/100 · ${d.active_count} active (last ${d.lookback_days}d)`;

  document.getElementById("bullKpiTopPat").textContent = top ? `${top.pattern} (${top.winrate_20d}%)` : "None Active";
  document.getElementById("bullKpiTopStats").textContent = top
    ? `20d Avg ${fmtPct(top.avg_ret_20d)} · PF ${top.pf_20d} · Edge +${top.edge_vs_random_20d}%`
    : "Try expanding lookback to 10 days or scan watchlist";

  document.getElementById("bullKpiTrend").textContent = `${tr.supertrend_bullish ? "SuperTrend BULL" : "SuperTrend BEAR"} · ${tr.above_sma200 ? ">200 SMA" : "<200 SMA"}`;
  document.getElementById("bullKpiTrendSub").textContent = `RSI(14) ${fmtNum(tr.rsi14, 1)} · RSI(2) ${fmtNum(tr.rsi2, 1)} · RelVol ${tr.rel_vol_ratio ?? "—"}x`;

  document.getElementById("bullKpiPlan").textContent = `${fmtPrice(tp.entry_ref)} → ${fmtPrice(tp.target_2)}`;
  document.getElementById("bullKpiPlanSub").textContent = `Stop ${fmtPrice(tp.stop_loss)} (-${tp.risk_pct}%) · T1 ${fmtPrice(tp.target_1)} · ATR $${tp.atr14}`;

  const tfLbl = d.timeframe_label || (d.timeframe || "1D").toUpperCase();
  document.getElementById("bullishChartTitle").textContent = `${d.symbol} · ${tfLbl} (${fmtPrice(tr.price)})`;
  document.getElementById("bullishChartMeta").textContent = `${tfLbl} · As of ${d.as_of} · EMA20 ${fmtPrice(tr.ema20)} · SMA50 ${fmtPrice(tr.sma50)} · SMA200 ${fmtPrice(tr.sma200)}`;
  renderBullishChart(d);

  const badge = document.getElementById("bullishActiveBadge");
  badge.textContent = `${d.active_count} signal${d.active_count === 1 ? "" : "s"}`;
  badge.className = `badge ${d.active_count > 0 ? "badge-pass" : "badge-tbd"}`;

  const sigWrap = document.getElementById("bullishActiveSignals");
  if (!d.active_signals?.length) {
    sigWrap.innerHTML = `<div class="empty-state" style="padding:20px;">No bullish pattern triggered in the last ${d.lookback_days} trading day(s) for ${d.symbol}. Check the 30-day timeline below or increase lookback.</div>`;
  } else {
    sigWrap.innerHTML = d.active_signals
      .map((s) => `
        <div class="bullish-sig-card ${s.winrate_20d >= 58 ? "edge-high" : s.winrate_20d >= 53 ? "edge-mid" : ""}">
          <div class="bullish-sig-head">
            <strong style="font-size:13px;color:#fff;">${s.pattern}</strong>
            <span class="badge ${s.winrate_20d >= 58 ? "badge-pass" : "badge-watch"}">${s.winrate_20d}% 20d WR</span>
          </div>
          <div class="bullish-sig-stats">
            <span class="bullish-stat-chip">${s.bars_ago === 0 ? "Today" : s.bars_ago + "d ago"} · ${s.trigger_date}</span>
            <span class="bullish-stat-chip">5d WR: ${s.winrate_5d}%</span>
            <span class="bullish-stat-chip text-emerald">20d Avg: ${fmtPct(s.avg_ret_20d)}</span>
            <span class="bullish-stat-chip">PF: ${s.pf_20d}</span>
          </div>
          <div class="muted" style="font-size:11.5px;line-height:1.4;">${s.description}</div>
        </div>`)
      .join("");
  }

  const tlBody = document.getElementById("bullishTimelineBody");
  const tl = d.recent_timeline || [];
  tlBody.innerHTML = !tl.length
    ? `<tr><td colspan="9" class="empty-state">No bullish patterns triggered in the past 30 trading days.</td></tr>`
    : tl
        .map((s) => `
          <tr>
            <td class="mono">${s.trigger_date}</td>
            <td class="mono">${s.bars_ago === 0 ? "<span class='badge badge-pass'>Today</span>" : s.bars_ago + "d ago"}</td>
            <td><strong>${s.pattern}</strong></td>
            <td><span class="badge badge-tbd">${s.category}</span></td>
            <td class="num">${fmtPrice(s.trigger_close)}</td>
            <td class="num">${s.winrate_5d}%</td>
            <td class="num ${s.winrate_20d >= 58 ? "text-emerald" : ""}"><strong>${s.winrate_20d}%</strong></td>
            <td class="num text-emerald">${fmtPct(s.avg_ret_20d)}</td>
            <td class="num">${s.pf_20d}</td>
          </tr>`)
        .join("");
}

async function runBullishAnalyze() {
  const sym = (document.getElementById("bullishSymInput").value || "AAPL").trim().toUpperCase();
  const lb = document.getElementById("bullishLookbackSelect").value || "5";
  const tf = state.bullishTimeframe || "1d";
  document.getElementById("bullishChartMeta").textContent = `Scanning ${sym} (${tf.toUpperCase()})...`;
  try {
    const data = await apiFetch(`/api/bullish/analyze?symbol=${encodeURIComponent(sym)}&lookback_days=${encodeURIComponent(lb)}&timeframe=${encodeURIComponent(tf)}`);
    renderBullishAnalysis(data);
  } catch (err) {
    showToast(`Bullish Lab Error: ${err.message}`);
    document.getElementById("bullishChartMeta").textContent = err.message;
  }
}

async function runBullishScreen() {
  const tickers = document.getElementById("bullishWatchlistInput").value.trim();
  const lb = document.getElementById("bullishLookbackSelect").value || "5";
  const tbody = document.getElementById("bullishScreenBody");
  tbody.innerHTML = `<tr><td colspan="12" class="empty-state">Scanning trade ideas across 66 bullish patterns...</td></tr>`;
  try {
    const data = await apiFetch(`/api/bullish/screen?tickers=${encodeURIComponent(tickers)}&lookback_days=${encodeURIComponent(lb)}`);
    const rows = data.results || [];
    tbody.innerHTML = !rows.length
      ? `<tr><td colspan="12" class="empty-state">No tickers scanned.</td></tr>`
      : rows
          .map((r) => {
            if (r.error) return `<tr><td class="mono"><strong>${r.symbol}</strong></td><td colspan="11" class="muted">${r.error}</td></tr>`;
            return `
              <tr data-bull-sym="${r.symbol}">
                <td><strong class="mono">${r.symbol}</strong></td>
                <td class="num">${fmtPrice(r.price)}</td>
                <td>${bullishVerdictBadge(r.verdict)}</td>
                <td class="num"><strong>${r.confluence_score}</strong></td>
                <td class="num">${r.active_count}</td>
                <td>${r.top_pattern ? `<strong>${r.top_pattern}</strong> <span class="muted">(${r.top_bars_ago === 0 ? "Today" : r.top_bars_ago + "d"})</span>` : "<span class='muted'>—</span>"}</td>
                <td class="num ${r.top_winrate_20d >= 58 ? "text-emerald" : ""}">${r.top_winrate_20d != null ? r.top_winrate_20d + "%" : "—"}</td>
                <td class="num text-emerald">${r.top_avg_ret_20d != null ? fmtPct(r.top_avg_ret_20d) : "—"}</td>
                <td><span class="badge ${r.supertrend_bullish ? "badge-pass" : "badge-fail"}">${r.supertrend_bullish ? "BULL" : "BEAR"}</span></td>
                <td class="num">${fmtNum(r.rsi14, 1)}</td>
                <td class="num">${r.rel_vol_ratio != null ? r.rel_vol_ratio + "x" : "—"}</td>
                <td class="num muted">${fmtPrice(r.stop_loss)} / ${fmtPrice(r.target_2)}</td>
              </tr>`;
          })
          .join("");
    tbody.querySelectorAll("tr[data-bull-sym]").forEach((tr) => {
      tr.addEventListener("click", () => {
        document.getElementById("bullishSymInput").value = tr.dataset.bullSym;
        runBullishAnalyze();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="12" class="empty-state text-rose">${err.message}</td></tr>`;
  }
}

async function loadBullishLibrary() {
  if (state.bullishLibrary.length) {
    renderBullishLibrary();
    return;
  }
  try {
    const data = await apiFetch("/api/bullish/library");
    state.bullishLibrary = data.patterns || [];
    state.bullishLibSummary = data.summary || {};
    const sm = state.bullishLibSummary;
    if (sm.stocks_tested) {
      document.getElementById("bullishLibSummary").textContent =
        `Top ${sm.stocks_tested} US Stocks (${sm.date_start} to ${sm.date_end}) · SPY 2Y: +${sm.spy_2y_return_pct}% · Random 20d WinRate: ${sm.baseline_winrate_20d}% (+${sm.baseline_avgret_20d}%)`;
    }
    renderBullishLibrary();
  } catch (err) {
    document.getElementById("bullishLibBody").innerHTML = `<tr><td colspan="10" class="empty-state text-rose">${err.message}</td></tr>`;
  }
}

function renderBullishLibrary() {
  const q = (document.getElementById("bullishLibSearch").value || "").trim().toLowerCase();
  const cat = state.bullishLibCat;
  const rows = state.bullishLibrary.filter((p) => {
    if (cat !== "ALL" && p.category !== cat) return false;
    if (q && !p.name.toLowerCase().includes(q) && !(p.description || "").toLowerCase().includes(q)) return false;
    return true;
  });
  const tbody = document.getElementById("bullishLibBody");
  tbody.innerHTML = !rows.length
    ? `<tr><td colspan="10" class="empty-state">No patterns match filter.</td></tr>`
    : rows
        .map((p) => `
          <tr title="${(p.description || "").replace(/"/g, "&quot;")}">
            <td><strong>${p.name}</strong></td>
            <td><span class="badge badge-tbd">${p.category}</span></td>
            <td class="num">${p.trades_n.toLocaleString()}</td>
            <td class="num">${p.winrate_5d}%</td>
            <td class="num">${p.winrate_10d}%</td>
            <td class="num ${p.winrate_20d >= 58 ? "text-emerald" : ""}">
              <div class="inline-edge-bar">
                <div class="inline-edge-track"><div class="inline-edge-fill" style="width:${Math.min(100, p.winrate_20d)}%"></div></div>
                <strong>${p.winrate_20d}%</strong>
              </div>
            </td>
            <td class="num ${p.avg_ret_20d > 0 ? "text-emerald" : "text-rose"}">${fmtPct(p.avg_ret_20d)}</td>
            <td class="num">${p.pf_20d}</td>
            <td class="num ${p.edge_vs_random_20d > 0 ? "text-emerald" : "text-rose"}">${fmtPct(p.edge_vs_random_20d)}</td>
            <td class="num">${p.beat_spy_20d}%</td>
          </tr>`)
        .join("");
}

function initBullishTab() {
  loadBullishLibrary();
  runBullishAnalyze();
}

document.getElementById("btnBullishAnalyze").addEventListener("click", runBullishAnalyze);
document.getElementById("bullishSymInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") runBullishAnalyze();
});
document.getElementById("bullishLookbackSelect").addEventListener("change", runBullishAnalyze);
document.querySelectorAll(".bullish-quick-sym").forEach((b) => {
  b.addEventListener("click", () => {
    document.getElementById("bullishSymInput").value = b.dataset.sym;
    runBullishAnalyze();
  });
});
document.getElementById("btnBullishScreen").addEventListener("click", runBullishScreen);
document.querySelectorAll(".bullish-preset-list").forEach((b) => {
  b.addEventListener("click", () => {
    document.getElementById("bullishWatchlistInput").value = b.dataset.list;
    runBullishScreen();
  });
});
document.getElementById("btnBullishLoadEarningsPass").addEventListener("click", () => {
  const passTickers = (state.stocks || [])
    .filter((s) => s.strategy_status === "PASS")
    .map((s) => s.ticker)
    .slice(0, 25);
  if (!passTickers.length) {
    showToast("No cached Earnings PASS tickers yet — run a Live Scan first or enter custom tickers.");
    return;
  }
  document.getElementById("bullishWatchlistInput").value = passTickers.join(",");
  runBullishScreen();
});
document.getElementById("bullishLibSearch").addEventListener("input", renderBullishLibrary);
bindPillGroup("bullishLibCatPills", "cat", "bullishLibCat", renderBullishLibrary);
bindPillGroup("bullishTimeframePills", "btf", "bullishTimeframe", runBullishAnalyze);

// =========================================================================
// MULTI-STRATEGY RECOMMENDATION AGENT (3:1 R:R EXECUTION ENGINE)
// =========================================================================
function recActionBadgeClass(action) {
  if (action === "STRONG BUY") return "badge-strong-buy";
  if (action === "BUY") return "badge-buy";
  if (action === "WATCH") return "badge-watch";
  return "badge-fail";
}

function getSelectedRecPlan(item) {
  if (!item) return null;
  if (state.recEntryMode === "pullback" && item.pullback_plan) return item.pullback_plan;
  return item.market_plan || item.trade_plan;
}

function renderRecKpis(data) {
  const sum = data?.summary || {};
  const top = sum.top_pick;
  const riskUsd = Math.max(50, Number(document.getElementById("recRiskBudget")?.value) || 500);
  const topPlan = getSelectedRecPlan(top);

  document.getElementById("recKpiRow").innerHTML = `
    <div class="kpi-box">
      <div class="kpi-top">
        <span>Actionable Buy Signals</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num">${(sum.strong_buy_count || 0) + (sum.buy_count || 0)}</span>
        <span class="delta-pill pos">${sum.strong_buy_count || 0} Strong · ${sum.buy_count || 0} Buy</span>
      </div>
      <div class="kpi-sub">from ${sum.scanned_count || 0} multi-strategy candidates</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-top">
        <span>#1 Composite Pick</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num">${top ? top.symbol : "—"}</span>
        <span class="delta-pill ${top && top.composite_score >= 65 ? "pos" : "blue"}">${top ? `${top.composite_score}/100` : "—"}</span>
      </div>
      <div class="kpi-sub">${top ? `${top.aligned_count}/${top.total_engines} engines aligned (${top.action})` : "Run scan"}</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-top">
        <span>Locked Target R:R</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num text-emerald">3.00:1</span>
        <span class="delta-pill pos">+$${(riskUsd * 3).toLocaleString()} TP</span>
      </div>
      <div class="kpi-sub">${topPlan ? `Risk -$${riskUsd} → +${topPlan.reward_pct}% (${top.symbol})` : `Risk -$${riskUsd} per trade`}</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-top">
        <span>Engines Synthesized</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num">3 / 3</span>
        <span class="delta-pill blue">${data?.agent?.state || "READY"}</span>
      </div>
      <div class="kpi-sub">Earnings · Bullish 67 · ACF 10-K (${sum.historical_pass_eval || 0} hist evals)</div>
    </div>
  `;
}

function renderRecDetail(item) {
  const container = document.getElementById("recDetailContainer");
  if (!item) {
    container.innerHTML = `<div class="card" style="padding:28px;text-align:center;color:var(--text-muted);">Select a stock or enter any ticker above to compute a multi-strategy 3:1 trade plan.</div>`;
    return;
  }

  const plan = getSelectedRecPlan(item);
  const riskUsd = Math.max(50, Number(document.getElementById("recRiskBudget")?.value) || 500);
  const riskPerShare = Math.max(0.01, plan.entry - plan.stop_loss);
  const shares = Math.max(1, Math.floor(riskUsd / riskPerShare));
  const capitalReq = shares * plan.entry;
  const estProfit = shares * (plan.take_profit - plan.entry);
  const estLoss = shares * riskPerShare;

  const scorePct = Math.max(0, Math.min(100, item.composite_score || 0));
  const circ = 2 * Math.PI * 30;
  const ringOffset = circ * (1 - scorePct / 100);
  const ringStroke = item.action === "STRONG BUY" ? "#10b981" : item.action === "BUY" ? "#3b82f6" : item.action === "WATCH" ? "#f59e0b" : "#f43f5e";

  const stEarn = item.strategies?.earnings || {};
  const stBull = item.strategies?.bullish || {};
  const stAcf = item.strategies?.acf || {};

  container.innerHTML = `
    <div class="rec-hero-grid">
      <div class="card" style="padding:18px 20px;display:flex;flex-direction:column;justify-content:space-between;gap:12px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:14px;">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">
              <span class="badge ${recActionBadgeClass(item.action)}">${item.action}</span>
              <span class="badge badge-tbd">${item.aligned_count}/${item.total_engines} Strategies Aligned</span>
              <span class="mono muted" style="font-size:11px;">Live $${Number(item.live_price).toFixed(2)}</span>
            </div>
            <h2 style="font-size:21px;color:#fff;margin-bottom:3px;">${item.symbol} — ${item.name || item.symbol}</h2>
            <p class="muted" style="font-size:12px;">Analyzed ${item.analyzed_at || "Live"} · Aligned: ${(item.aligned_engines || []).join(", ") || "Neutral"}</p>
          </div>
          <div class="acf-ring-wrap">
            <svg class="acf-ring" viewBox="0 0 72 72">
              <circle class="ring-bg" cx="36" cy="36" r="30"/>
              <circle class="ring-fg" cx="36" cy="36" r="30" stroke="${ringStroke}" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${ringOffset.toFixed(1)}"/>
            </svg>
            <div style="position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;width:72px;height:72px;margin-top:-72px;">
              <strong style="font-family:var(--font-mono);font-size:17px;color:#fff;">${item.composite_score}</strong>
              <span style="font-size:9px;color:var(--text-dim);">/ 100</span>
            </div>
          </div>
        </div>

        <div class="rec-rationale-list">
          ${(item.rationale || []).map((r) => `<div class="rec-rationale-item">${r}</div>`).join("")}
        </div>
      </div>

      <div class="rec-ticket">
        <div class="rec-ticket-head">
          <div>
            <div style="font-size:11px;text-transform:uppercase;letter-spacing:0.06em;color:var(--text-dim);">Execution Ticket · ${plan.entry_type}</div>
            <h3 style="font-size:16px;color:#fff;margin-top:2px;">Exact Entry, SL (-1R) &amp; TP (+3R)</h3>
          </div>
          <span class="rec-rr-chip">R:R ${plan.rr_ratio.toFixed(2)} : 1</span>
        </div>

        <div class="rec-level-grid">
          <div class="rec-level entry">
            <div class="lvl-lbl">Enter Price (0R)</div>
            <div class="lvl-px">$${plan.entry.toFixed(2)}</div>
            <div class="lvl-sub">${shares} shs · $${Math.round(capitalReq).toLocaleString()}</div>
          </div>
          <div class="rec-level sl">
            <div class="lvl-lbl">SL / Stop Loss (-1R)</div>
            <div class="lvl-px">$${plan.stop_loss.toFixed(2)}</div>
            <div class="lvl-sub">-${plan.risk_pct.toFixed(2)}% (-$${Math.round(estLoss).toLocaleString()})</div>
          </div>
          <div class="rec-level tp">
            <div class="lvl-lbl">TP / Take Profit (+3R)</div>
            <div class="lvl-px">$${plan.take_profit.toFixed(2)}</div>
            <div class="lvl-sub">+${plan.reward_pct.toFixed(2)}% (+$${Math.round(estProfit).toLocaleString()})</div>
          </div>
        </div>

        <div class="rec-ladder">
          <div class="rec-ladder-labels">
            <span>Anchor: ${plan.stop_anchor}</span>
            <span>Risk $${plan.risk_per_share.toFixed(2)}/sh → Profit $${plan.reward_per_share.toFixed(2)}/sh</span>
          </div>
          <div class="rec-ladder-bar"></div>
          <div class="rec-ladder-ticks">
            <span>SL $${plan.stop_loss.toFixed(2)}</span>
            <span>Enter $${plan.entry.toFixed(2)}</span>
            <span>+1R $${plan.breakeven_1r.toFixed(2)} / +2R $${plan.scale_2r.toFixed(2)}</span>
            <span>TP $${plan.take_profit.toFixed(2)}</span>
          </div>
        </div>

        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:11.5px;color:var(--text-muted);">
          <span>${plan.fv_alignment || "ATR & Structural 3:1 Risk Plan"}</span>
          <div style="display:flex;gap:6px;">
            <button class="ctrl-btn" style="padding:5px 9px;font-size:11px;" onclick="document.getElementById('bullishSymInput').value='${item.symbol}';switchTab('bullish');runBullishAnalyze();">Chart ↗</button>
            <button class="ctrl-btn" style="padding:5px 9px;font-size:11px;" onclick="document.getElementById('acfSymInput').value='${item.symbol}';switchTab('acf');runAcfAnalyze();">10-K ACF ↗</button>
          </div>
        </div>
      </div>
    </div>

    <div class="rec-pillars-grid">
      <div class="rec-pillar-card ${stEarn.bullish ? "aligned" : ""}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>1. Earnings / Teacher Strategy</strong>
          <span class="badge ${stEarn.bullish ? "badge-pass" : "badge-tbd"}">${stEarn.score_pct ?? 0}/100</span>
        </div>
        <div class="muted" style="font-size:11.5px;">${stEarn.mode_label || "Technical Rules"}</div>
        <div class="detail-rows" style="margin-top:4px;">
          <div class="detail-row"><span>Strategy Status</span><strong class="mono">${stEarn.status || "—"} (${stEarn.raw_score || "—"})</strong></div>
          <div class="detail-row"><span>Earnings Date</span><strong class="mono">${stEarn.earnings_date || "No 0–7d Report"}</strong></div>
          <div class="detail-row"><span>RSI(14) / Rel Vol</span><strong class="mono">${stEarn.rsi ?? "—"} / ${stEarn.rel_vol ? `${stEarn.rel_vol}x` : "—"}</strong></div>
        </div>
      </div>

      <div class="rec-pillar-card ${stBull.bullish ? "aligned" : ""}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>2. Bullish Ideas Lab (67)</strong>
          <span class="badge ${stBull.bullish ? "badge-pass" : "badge-tbd"}">${stBull.score_pct ?? 0}/100</span>
        </div>
        <div class="muted" style="font-size:11.5px;">${stBull.verdict || "No Signal"} · ${stBull.active_count || 0} active triggers</div>
        <div class="detail-rows" style="margin-top:4px;">
          <div class="detail-row"><span>Top Setup</span><strong class="mono">${stBull.top_pattern || "None"}</strong></div>
          <div class="detail-row"><span>20d Empirical Edge</span><strong class="mono text-emerald">${stBull.winrate_20d ? `${stBull.winrate_20d}% WR (PF ${stBull.pf_20d})` : "—"}</strong></div>
          <div class="detail-row"><span>Trend / ATR(14)</span><strong class="mono">${stBull.supertrend_bullish ? "SuperTrend BULL" : "SuperTrend BEAR"} · $${stBull.atr14 ?? "—"}</strong></div>
        </div>
      </div>

      <div class="rec-pillar-card ${stAcf.bullish ? "aligned" : ""}">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <strong>3. ACF 10-K Fundamental</strong>
          <span class="badge ${stAcf.bullish ? "badge-pass" : "badge-tbd"}">${stAcf.score_pct !== null && stAcf.score_pct !== undefined ? `${stAcf.score_pct}/100` : "N/A"}</span>
        </div>
        <div class="muted" style="font-size:11.5px;">${stAcf.signal || "Unavailable"}</div>
        <div class="detail-rows" style="margin-top:4px;">
          <div class="detail-row"><span>Blended Fair Value</span><strong class="mono">${stAcf.blended_fv ? `$${stAcf.blended_fv.toFixed(2)} (${fmtPct(stAcf.upside_pct)})` : "—"}</strong></div>
          <div class="detail-row"><span>MC P(Undervalued)</span><strong class="mono">${stAcf.mc_prob_pct !== null && stAcf.mc_prob_pct !== undefined ? `${stAcf.mc_prob_pct}%` : "—"}</strong></div>
          <div class="detail-row"><span>WACC / NetDebt/EBITDA</span><strong class="mono">${stAcf.wacc_pct ? `${stAcf.wacc_pct}% / ${stAcf.nd_ebitda}x` : "—"}</strong></div>
        </div>
      </div>
    </div>
  `;
}

function renderRecTable() {
  const tbody = document.getElementById("recTableBody");
  let rows = state.recData?.recommendations || [];
  if (state.recFilter === "BUY") {
    rows = rows.filter((r) => r.action === "STRONG BUY" || r.action === "BUY");
  }
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="11" class="empty-state">No recommendations matching current filter.</td></tr>`;
    return;
  }
  tbody.innerHTML = rows
    .map((r) => {
      const p = getSelectedRecPlan(r);
      const earn = r.strategies?.earnings || {};
      const bull = r.strategies?.bullish || {};
      const acf = r.strategies?.acf || {};
      const isSelected = state.recSelected?.symbol === r.symbol;
      return `
        <tr data-rec-sym="${r.symbol}" style="${isSelected ? "background:rgba(59,130,246,0.12);" : ""}">
          <td><div class="ticker-main"><strong>${r.symbol}</strong><span class="sub" style="max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${r.name || ""}</span></div></td>
          <td><span class="badge ${recActionBadgeClass(r.action)}">${r.action}</span></td>
          <td class="num"><strong class="mono">${r.composite_score}</strong>/100</td>
          <td class="num"><span class="badge badge-tbd">${r.aligned_count}/${r.total_engines}</span></td>
          <td><span class="mono" style="font-size:11px;">${earn.has_upcoming_earnings ? `${earn.status} (${earn.days_before}d)` : `Tech ${earn.score_pct}%`}</span></td>
          <td><span class="mono" style="font-size:11px;">${bull.top_pattern ? `${bull.winrate_20d}% (${bull.active_count})` : `${bull.score_pct}/100`}</span></td>
          <td><span class="mono ${acf.upside_pct > 0 ? "text-emerald" : "muted"}" style="font-size:11px;">${acf.blended_fv ? `$${acf.blended_fv.toFixed(0)} (${fmtPct(acf.upside_pct)})` : "N/A"}</span></td>
          <td class="num"><strong class="mono">$${p.entry.toFixed(2)}</strong></td>
          <td class="num text-rose"><span class="mono">$${p.stop_loss.toFixed(2)}</span><br><span class="muted" style="font-size:10px;">-${p.risk_pct.toFixed(1)}%</span></td>
          <td class="num text-emerald"><strong class="mono">$${p.take_profit.toFixed(2)}</strong><br><span class="muted" style="font-size:10px;">+${p.reward_pct.toFixed(1)}%</span></td>
          <td class="num"><span class="badge badge-pass">3:1</span></td>
        </tr>`;
    })
    .join("");

  tbody.querySelectorAll("tr[data-rec-sym]").forEach((tr) => {
    tr.addEventListener("click", () => {
      const match = (state.recData?.recommendations || []).find((x) => x.symbol === tr.dataset.recSym);
      if (match) {
        state.recSelected = match;
        document.getElementById("recSymInput").value = match.symbol;
        renderRecDetail(match);
        renderRecTable();
        document.getElementById("recDetailContainer")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
  });
}

function buildMiniSparkSvg(values, stroke = "#38bdf8") {
  const pts = values && values.length >= 2 ? values : [100, 101];
  const w = 110, h = 28, pad = 3;
  const minV = Math.min(...pts), maxV = Math.max(...pts), span = Math.max(0.01, maxV - minV);
  const poly = pts
    .map((v, i) => {
      const x = pad + (i / (pts.length - 1)) * (w - pad * 2);
      const y = pad + (1 - (v - minV) / span) * (h - pad * 2);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><polyline points="${poly}" fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
}

function renderMacroPulseBanner(containerId, macro) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!macro) {
    el.innerHTML = `<div class="muted" style="font-size:12px;">Fetching live S&amp;P 500 direction and economic headlines...</div>`;
    return;
  }
  const spx = macro.spx || {};
  const vix = macro.vix || {};
  const tnx = macro.treasury_10y || {};
  const regime = macro.regime || "Constructive Selective";
  const regCls = regime.includes("Risk-On")
    ? "badge-pass"
    : regime.includes("Defensive")
    ? "badge-fail"
    : regime.includes("Mixed")
    ? "badge-watch"
    : "badge-buy";
  const spxUp = Number(spx.change_5d_pct || 0) >= 0;
  const newsHtml = (macro.headlines || [])
    .slice(0, 4)
    .map((n) => {
      const sCls = n.sentiment === "Supportive" ? "text-emerald" : n.sentiment === "Cautious" ? "text-rose" : "muted";
      return `
        <div class="macro-news-chip">
          <div style="display:flex;justify-content:space-between;gap:6px;margin-bottom:3px;font-size:10.5px;">
            <strong style="color:#7dd3fc;">${escHtml(n.topic || "Economy")}</strong>
            <span class="${sCls}" style="font-weight:600;">${escHtml(n.sentiment || "Neutral")}</span>
          </div>
          <div>${escHtml(n.title)}</div>
        </div>`;
    })
    .join("");

  el.innerHTML = `
    <div class="macro-top-row">
      <div style="flex:1;min-width:260px;">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="badge ${regCls}">${escHtml(regime)}</span>
          <strong style="color:#fff;font-size:14px;">S&amp;P 500 &amp; Economic Pulse</strong>
          <span class="muted" style="font-size:11.5px;">Favors: ${escHtml(macro.preferred_style || "Quality setups")}</span>
        </div>
        <div class="macro-story-text">${escHtml(macro.plain_summary || "")}</div>
      </div>
      <div class="macro-metrics-strip">
        <div class="macro-stat-pill">
          ${buildMiniSparkSvg(spx.spark, spxUp ? "#10b981" : "#f43f5e")}
          <div>
            <div style="font-size:10px;color:var(--text-dim);">S&amp;P 500</div>
            <strong class="mono">${spx.price ? Number(spx.price).toLocaleString() : "—"}</strong>
            <span class="${spxUp ? "text-emerald" : "text-rose"}" style="font-size:11px;margin-left:3px;">${Number(spx.change_5d_pct || 0) >= 0 ? "+" : ""}${Number(spx.change_5d_pct || 0).toFixed(1)}% wk</span>
          </div>
        </div>
        <div class="macro-stat-pill">
          <div>
            <div style="font-size:10px;color:var(--text-dim);">Volatility (VIX)</div>
            <strong>${escHtml(vix.mood || "Calm")}</strong>
            <span class="muted" style="font-size:11px;margin-left:3px;">(${vix.level ?? "—"})</span>
          </div>
        </div>
        <div class="macro-stat-pill">
          <div>
            <div style="font-size:10px;color:var(--text-dim);">10Y Treasury</div>
            <strong>${tnx.yield_pct !== null && tnx.yield_pct !== undefined ? `${tnx.yield_pct}%` : "—"}</strong>
            <span class="muted" style="font-size:11px;margin-left:3px;">${tnx.change_5d_bps > 0 ? "rising" : tnx.change_5d_bps < 0 ? "cooling" : "steady"}</span>
          </div>
        </div>
      </div>
    </div>
    ${newsHtml ? `<div class="macro-news-grid">${newsHtml}</div>` : ""}`;
}

function renderLongSuggestions(payload) {
  const grid = document.getElementById("recLongSuggestGrid");
  if (!grid) return;
  if (payload?.macro_env) renderMacroPulseBanner("recMacroBanner", payload.macro_env);
  const picks = payload?.suggestions || [];
  if (!picks.length) {
    grid.innerHTML = `<div class="muted" style="font-size:12px;padding:10px 0;">${payload?.warming ? "Evaluating S&P 500 trend, economic headlines, 10-K fair value, and pattern setups for top Long picks..." : "Click 'Suggest Macro Longs & Record to Journal' to generate & save fresh Long picks."}</div>`;
    return;
  }
  grid.innerHTML = picks
    .map((p) => {
      const plan = p.trade_plan || p.market_plan || {};
      const mScore = Number((p.macro || {}).macro_fit_score || 60);
      const lScore = Number(p.long_score || p.composite_score || 65);
      return `
        <div class="long-pick-card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
            <div>
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                <strong style="font-size:15px;color:#fff;">${escHtml(p.symbol)}</strong>
                <span class="badge badge-side-long">LONG IDEA</span>
                <span class="badge ${recActionBadgeClass(p.action)}">${escHtml(p.action)}</span>
              </div>
              <div class="muted" style="font-size:11.5px;margin-top:2px;">${escHtml(p.name || p.symbol)} · Live $${Number(p.live_price || 0).toFixed(2)}</div>
            </div>
            <div style="text-align:right;">
              <strong class="text-sky" style="font-size:14px;">${lScore}/100</strong>
              <div class="muted" style="font-size:10.5px;">Macro Fit ${mScore}/100</div>
            </div>
          </div>
          <div class="viz-meter-track" title="Long Conviction Strength">
            <div class="viz-meter-fill sky" style="width:${Math.min(100, Math.max(15, lScore))}%;"></div>
          </div>
          <div style="display:flex;justify-content:space-between;font-size:11.5px;color:#cbd5e1;">
            <span>Stop: <strong class="text-rose">$${Number(plan.stop_loss || 0).toFixed(2)}</strong></span>
            <span>Enter: <strong>$${Number(plan.entry || p.live_price || 0).toFixed(2)}</strong></span>
            <span>3:1 Goal: <strong class="text-emerald">$${Number(plan.take_profit || 0).toFixed(2)}</strong></span>
          </div>
          <div class="why-taken-inline">${escHtml(p.why_taken || "")}</div>
        </div>`;
    })
    .join("");
}

async function loadLongSuggestions(forceRun = false) {
  const grid = document.getElementById("recLongSuggestGrid");
  const btn = document.getElementById("btnSuggestLongMacro");
  if (btn && forceRun) {
    btn.disabled = true;
    btn.textContent = "Analyzing SPX500 & Longs...";
  }
  try {
    let data = await apiFetch(forceRun ? "/api/recommendations/long-suggest/run" : "/api/recommendations/long-suggest", {
      method: forceRun ? "POST" : "GET",
    });
    if (data.macro_env) renderMacroPulseBanner("recMacroBanner", data.macro_env);
    renderLongSuggestions(data);
    if (data.warming) {
      for (let i = 0; i < 24; i++) {
        await new Promise((r) => setTimeout(r, 2500));
        const poll = await apiFetch("/api/recommendations/long-suggest");
        if (!poll.warming || (poll.suggestions || []).length > 0) {
          data = poll;
          renderLongSuggestions(poll);
          if (!poll.warming) break;
        }
      }
    }
    if (forceRun && !data.warming) {
      showToast(`Generated ${data.suggestions?.length || 0} Macro Long picks and synced Journal Diagram 3.`);
      if (state.journalLoadedOnce) loadJointJournal(false);
    }
  } catch (err) {
    if (grid) grid.innerHTML = `<div class="muted" style="font-size:12px;">Macro Long Suggest note: ${escHtml(err.message)}</div>`;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "Suggest Macro Longs & Record to Journal";
    }
  }
}

function renderRecommendationsView() {
  if (state.recData?.macro_env) renderMacroPulseBanner("recMacroBanner", state.recData.macro_env);
  renderRecKpis(state.recData);
  renderRecDetail(state.recSelected || state.recData?.summary?.top_pick);
  renderRecTable();
}

async function loadRecommendations(forceRefresh = false) {
  const btn = document.getElementById("btnRunRecAgent");
  const orig = "Refresh 3:1 Scan";
  btn.disabled = true;
  btn.textContent = "Scanning All Strategies...";
  try {
    let data = await apiFetch(forceRefresh ? "/api/recommendations/run" : "/api/recommendations", {
      method: forceRefresh ? "POST" : "GET",
    });

    if (data.warming) {
      if (data.recommendations && data.recommendations.length > 0) {
        state.recData = data;
        if (!state.recSelected) {
          state.recSelected = data.summary?.top_pick || data.recommendations?.[0] || null;
        }
        renderRecommendationsView();
      } else {
        document.getElementById("recDetailContainer").innerHTML =
          `<div class="card" style="padding:28px;text-align:center;color:var(--text-muted);">Recommendation Agent is synthesizing Earnings, Bullish Ideas Lab (67), and ACF 10-K in the background... Results will appear automatically.</div>`;
      }

      for (let attempt = 0; attempt < 40; attempt++) {
        await new Promise((r) => setTimeout(r, 2500));
        try {
          const poll = await apiFetch("/api/recommendations");
          if (!poll.warming && (poll.recommendations || []).length > 0) {
            data = poll;
            break;
          }
          if (poll.recommendations && poll.recommendations.length > 0 && !forceRefresh) {
            data = poll;
            break;
          }
        } catch (_) {
          // Tolerate transient cold-boot / busy ticks while polling
        }
      }
    }

    state.recData = data;
    if (!state.recSelected || forceRefresh) {
      state.recSelected = data.summary?.top_pick || data.recommendations?.[0] || null;
    }
    const buyCount = (data.summary?.strong_buy_count || 0) + (data.summary?.buy_count || 0);
    document.getElementById("navRecBadge").textContent = buyCount > 0 ? `${buyCount} · 3:1` : "3:1";
    renderRecommendationsView();
    if (forceRefresh && !data.warming) {
      showToast(`Recommendation Agent ranked ${data.summary?.scanned_count || 0} stocks across all 3 engines (3:1 R:R).`);
    }
  } catch (err) {
    const box = document.getElementById("recDetailContainer");
    box.innerHTML = `<div class="card" style="padding:20px;color:#fda4af;"></div>`;
    box.firstElementChild.textContent = `Recommendation Agent error: ${err.message}`;
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

async function analyzeRecommendationTicker(symOverride = null) {
  const inp = document.getElementById("recSymInput");
  const sym = (symOverride || inp.value || "NVDA").trim().toUpperCase();
  if (!sym) return;
  inp.value = sym;
  const btn = document.getElementById("btnAnalyzeRecTicker");
  const orig = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Synthesizing...";
  try {
    const res = await apiFetch(`/api/recommendations/analyze?symbol=${encodeURIComponent(sym)}&entry_mode=${state.recEntryMode}`);
    state.recSelected = res;
    if (state.recData?.recommendations) {
      const idx = state.recData.recommendations.findIndex((r) => r.symbol === res.symbol);
      if (idx >= 0) state.recData.recommendations[idx] = res;
      else state.recData.recommendations.unshift(res);
    } else {
      state.recData = {
        agent: { state: "READY", rr_target: "3:1" },
        summary: { scanned_count: 1, strong_buy_count: res.action === "STRONG BUY" ? 1 : 0, buy_count: res.action === "BUY" ? 1 : 0, top_pick: res },
        recommendations: [res],
      };
    }
    renderRecommendationsView();
  } catch (err) {
    showToast(`Could not generate 3:1 plan for ${sym}: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

document.getElementById("btnRunRecAgent").addEventListener("click", () => {
  loadRecommendations(true);
  loadLongSuggestions(true);
});
document.getElementById("btnSuggestLongMacro").addEventListener("click", () => loadLongSuggestions(true));
document.getElementById("btnAnalyzeRecTicker").addEventListener("click", () => analyzeRecommendationTicker());
document.getElementById("recSymInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") analyzeRecommendationTicker();
});
document.getElementById("recRiskBudget").addEventListener("input", () => {
  if (state.recData) renderRecommendationsView();
});
document.querySelectorAll(".rec-quick-sym").forEach((b) => {
  b.addEventListener("click", () => analyzeRecommendationTicker(b.dataset.sym));
});
document.getElementById("btnRecAnalyzePass").addEventListener("click", () => {
  const pass = (state.stocks || []).find((s) => s.strategy_status === "PASS");
  if (!pass) {
    showToast("No cached PASS ticker available right now.");
    return;
  }
  analyzeRecommendationTicker(pass.ticker);
});
bindPillGroup("recEntryModePills", "mode", "recEntryMode", () => {
  if (state.recData) renderRecommendationsView();
});
bindPillGroup("recFilterPills", "recfilter", "recFilter", () => {
  if (state.recData) renderRecTable();
});

// =========================================================================
// TEST 5K DEMO AGENT (DRIBBBLE PORTFOLIO STUDIO + 3:1 STRATEGY BENCHMARK)
// =========================================================================
function t5kStrategyBadgeClass(sname) {
  if (sname === "Pre-Earnings Strategy") return "badge-pass";
  if (sname === "Bullish Ideas Lab") return "badge-buy";
  if (sname === "ACF 10-K Valuation") return "badge-watch";
  if (sname === "Earnings Ignition (+20%)") return "badge-ignition";
  return "badge-strong-buy";
}

function t5kBuildSplineSvg(values, strokeColor, fillColor, dotBorder, highlightLabel) {
  const pts = values && values.length >= 2 ? values : [5000, 5000, 5000];
  const w = 380, h = 92, padX = 14, padY = 14;
  const minV = Math.min(...pts);
  const maxV = Math.max(...pts);
  const span = Math.max(10, maxV - minV);
  const coords = pts.map((v, i) => {
    const x = padX + (i / (pts.length - 1)) * (w - padX * 2);
    const y = padY + (1 - (v - minV) / span) * (h - padY * 2);
    return [x, y];
  });
  let d = `M ${coords[0][0].toFixed(1)} ${coords[0][1].toFixed(1)}`;
  for (let i = 1; i < coords.length; i++) {
    const [x0, y0] = coords[i - 1];
    const [x1, y1] = coords[i];
    const mx = ((x0 + x1) / 2).toFixed(1);
    d += ` C ${mx} ${y0.toFixed(1)}, ${mx} ${y1.toFixed(1)}, ${x1.toFixed(1)} ${y1.toFixed(1)}`;
  }
  const areaD = `${d} L ${coords[coords.length - 1][0].toFixed(1)} ${h} L ${coords[0][0].toFixed(1)} ${h} Z`;
  const midIdx = Math.max(0, Math.min(coords.length - 1, Math.floor(coords.length * 0.65)));
  const [hx, hy] = coords[midIdx];
  const pillTextCol = dotBorder === "#ffffff" ? "#6842ff" : "#ffffff";
  return `
    <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none" style="overflow:visible;">
      <path d="${areaD}" fill="${fillColor}" />
      <path d="${d}" fill="none" stroke="${strokeColor}" stroke-width="2.6" stroke-linecap="round" />
      <circle cx="${hx.toFixed(1)}" cy="${hy.toFixed(1)}" r="4.5" fill="#ffffff" stroke="${dotBorder}" stroke-width="2.5" />
      ${highlightLabel ? `<rect x="${(hx - 24).toFixed(1)}" y="${Math.max(0, hy - 26).toFixed(1)}" width="48" height="17" rx="5" fill="${dotBorder}" /><text x="${hx.toFixed(1)}" y="${Math.max(11, hy - 14).toFixed(1)}" text-anchor="middle" font-size="9" font-weight="700" fill="${pillTextCol}">${highlightLabel}</text>` : ""}
    </svg>
  `;
}

function renderTest5kDashboard(payload) {
  if (!payload || !payload.account) return;
  const acc = payload.account;
  const ag = payload.agent || {};
  const best = payload.best_strategy || {};
  const strats = payload.strategy_stats || [];
  const curve = payload.equity_curve || [];
  const trades = payload.trades || [];

  // Header & Sidebar badges
  const marketStatusTxt = ag.market_open
    ? `Market Open (${ag.ny_time || ""}) · Next scan ${ag.next_cycle_at || "5m"}`
    : `Market ${ag.market_session || "Closed"} · Next open ${ag.next_market_open || "09:30 EST"}`;
  document.getElementById("t5kStatusMeta").textContent =
    `Test 18K Smart Bot (${ag.state || "READY"}) · $${Number(acc.sleeve_target_usd || 3000).toLocaleString()}/strategy × 6 (${acc.unique_companies_count || 0} unique) · ${marketStatusTxt}`;
  document.getElementById("btnTest5kAutoToggle").textContent = `Auto-Trade: ${ag.auto_enabled ? "ON" : "OFF"}`;
  const exitSel = document.getElementById("t5kExitProfileSelect");
  if (exitSel && ag.exit_profile) exitSel.value = ag.exit_profile;
  document.getElementById("navTest5kBadge").textContent = `$${Math.round(acc.equity).toLocaleString()}`;

  // Equal 6-Strategy $3K Sleeve Allocation Cards
  const sleeveOrder = [
    ["Pre-Earnings Strategy", "Pre-Earnings"],
    ["Bullish Ideas Lab", "Bullish Lab 67"],
    ["ACF 10-K Valuation", "ACF 10-K"],
    ["Multi-Strategy Consensus", "Consensus"],
    ["Earnings Ignition (+20%)", "Ignition +20%"],
    ["Macro Long Suggestion", "Macro Long"],
  ];
  const findStrat = (name) => strats.find((s) => s.strategy_name === name) || { strategy_name: name, allocated_capital: 0, target_budget: acc.sleeve_target_usd || 3000, remaining_budget: acc.sleeve_target_usd || 3000, open_count: 0 };
  const sleeveCardsHtml = sleeveOrder
    .map(([fullName, shortName]) => {
      const st = findStrat(fullName);
      const alloc = Number(st.allocated_capital || 0);
      const target = Math.max(1, Number(st.target_budget || acc.sleeve_target_usd || 3000));
      const rem = Math.max(0, Number(st.remaining_budget ?? Math.max(0, target - alloc)));
      const pct = Math.min(100, Math.round((alloc / target) * 100));
      const isFull = alloc >= target;
      const remLabel = isFull ? `FULL (${st.open_count || 0}x)` : `+$${Math.round(rem).toLocaleString()} free`;
      return `
        <div class="t5k-alloc-mini ${isFull ? "full" : ""}" title="${fullName}: $${alloc.toFixed(0)} / $${target.toFixed(0)} target (${st.open_count || 0} open)">
          <div class="t5k-alloc-mini-top">
            <span class="t5k-alloc-mini-val">$${Math.round(alloc).toLocaleString()}</span>
            <span class="t5k-alloc-mini-rem">${remLabel}</span>
          </div>
          <div class="t5k-alloc-mini-bar"><div class="t5k-alloc-mini-fill" style="width:${Math.max(4, pct)}%;"></div></div>
          <div class="t5k-alloc-lbl">${shortName}</div>
        </div>
      `;
    })
    .join("");

  // Radial 3-Segment Gauge calculations (circumference radius 58)
  const r = 58;
  const c = 2 * Math.PI * r;
  const arcTotal = c * 0.75; // 270 degree gauge matching picture
  const eqBase = Math.max(1, acc.equity || 18000);
  const cashRatio = Math.max(0.08, Math.min(0.85, acc.cash_balance / eqBase));
  const posRatio = Math.max(0.05, Math.min(0.85 - cashRatio, acc.allocated_capital / eqBase));
  const targetRatio = Math.max(0.06, 1.0 - cashRatio - posRatio);

  const seg1Len = arcTotal * cashRatio;
  const seg2Len = arcTotal * posRatio;
  const seg3Len = arcTotal * targetRatio;

  // Row 1: 3 Dribbble Bento Cards
  document.getElementById("t5kBentoTop").innerHTML = `
    <!-- Card 1: Account Card (Purple-Platinum Split Debit Card + Balances) -->
    <div class="t5k-card">
      <div class="t5k-card-head">
        <span class="t5k-card-title">My $18K Challenge Account</span>
        <button class="t5k-chip-link" onclick="document.getElementById('t5kOrderSym').focus()">+ Open trade</button>
      </div>
      <div class="t5k-bank-card">
        <div class="t5k-bank-left">
          <div style="display:flex;align-items:center;gap:6px;">
            <span style="width:14px;height:14px;border-radius:50%;background:rgba(255,255,255,0.9);display:inline-block;"></span>
            <span style="width:14px;height:14px;border-radius:50%;background:rgba(255,255,255,0.45);margin-left:-8px;display:inline-block;"></span>
            <span style="font-size:10px;font-weight:700;letter-spacing:0.04em;opacity:0.95;">TEST 18K</span>
          </div>
          <div>
            <div style="font-size:16px;font-weight:800;margin-bottom:2px;">$${Number(acc.equity).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>
            <div class="t5k-bank-digits">**** 1800</div>
          </div>
        </div>
        <div class="t5k-bank-right">
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <strong style="font-size:15px;font-weight:800;letter-spacing:-0.03em;color:#f8fafc;">$3K &times; 6</strong>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#94a3b8" stroke-width="2"><path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/></svg>
          </div>
          <div style="display:flex;justify-content:space-between;align-items:center;">
            <span class="t5k-bank-digits" style="color:#cbd5e1;">${acc.open_count}/${acc.max_positions} ACTIVE</span>
            <span class="t5k-bank-digits" style="color:#cbd5e1;">1 STOCK / CO</span>
          </div>
        </div>
      </div>
      <div>
        <div class="t5k-ledger-row"><span>Starting Capital (+8K Added)</span><strong>$${Number(acc.starting_balance).toLocaleString(undefined, { minimumFractionDigits: 2 })}</strong></div>
        <div class="t5k-ledger-row"><span>Cash Ready to Deploy</span><strong>$${Number(acc.cash_balance).toLocaleString(undefined, { minimumFractionDigits: 2 })}</strong></div>
        <div class="t5k-ledger-row"><span>Unique Companies Traded</span><strong>${acc.unique_companies_count || 0} companies (Strict 1/Company)</strong></div>
        <div class="t5k-ledger-row"><span>Win Rate Track Record</span><strong>${acc.win_rate_pct !== null ? `${acc.win_rate_pct}% (${acc.wins} Won · ${acc.losses} Stopped)` : `${acc.open_count} Active Now`}</strong></div>
      </div>
    </div>

    <!-- Card 2: Equal Strategy Allocation ($3,000 x 6 Strategies) -->
    <div class="t5k-card">
      <div class="t5k-card-head">
        <span class="t5k-card-title">Equal Strategy Split ($3K &times; 6)</span>
        <button class="t5k-chip-link" onclick="document.getElementById('t5kStrategyBody').scrollIntoView({behavior:'smooth'})">View details &rsaquo;</button>
      </div>
      <div>
        <div class="t5k-big-num">$${Math.round(acc.allocated_capital).toLocaleString()}</div>
        <div style="font-size:12px;color:#94a3b8;margin-top:4px;">Capital deployed across 6 equal $${Number(acc.sleeve_target_usd || 3000).toLocaleString()} sleeves (${acc.total_trades} trades)</div>
      </div>
      <div class="t5k-alloc-bars t5k-alloc-6">
        ${sleeveCardsHtml}
      </div>
    </div>

    <!-- Card 3: Thick 3-Color Arc Gauge Card -->
    <div class="t5k-card">
      <div class="t5k-gauge-wrap">
        <div style="position:relative;width:168px;height:148px;display:flex;align-items:center;justify-content:center;">
          <svg viewBox="0 0 150 150" width="160" height="160" style="transform:rotate(135deg);">
            <circle cx="75" cy="75" r="${r}" fill="none" stroke="rgba(255,255,255,0.12)" stroke-width="13" stroke-dasharray="${arcTotal.toFixed(1)} ${c.toFixed(1)}" stroke-linecap="round"/>
            <circle cx="75" cy="75" r="${r}" fill="none" stroke="#f97352" stroke-width="13" stroke-dasharray="${seg1Len.toFixed(1)} ${c.toFixed(1)}" stroke-linecap="round"/>
            <circle cx="75" cy="75" r="${r}" fill="none" stroke="#facc15" stroke-width="13" stroke-dasharray="${seg2Len.toFixed(1)} ${c.toFixed(1)}" stroke-dashoffset="${(-seg1Len).toFixed(1)}" stroke-linecap="round"/>
            <circle cx="75" cy="75" r="${r}" fill="none" stroke="#7c5cff" stroke-width="13" stroke-dasharray="${seg3Len.toFixed(1)} ${c.toFixed(1)}" stroke-dashoffset="${(-(seg1Len + seg2Len)).toFixed(1)}" stroke-linecap="round"/>
          </svg>
          <div style="position:absolute;text-align:center;margin-top:4px;">
            <div style="font-size:26px;font-weight:800;color:#ffffff;letter-spacing:-0.03em;">$${Math.round(acc.cash_balance).toLocaleString()}</div>
            <div style="font-size:11.5px;color:#94a3b8;font-weight:500;">Available</div>
          </div>
        </div>
        <div class="t5k-gauge-legend">
          <span class="t5k-dot-leg"><i style="background:#f97352;"></i>Cash</span>
          <span class="t5k-dot-leg"><i style="background:#facc15;"></i>In Trades</span>
          <span class="t5k-dot-leg"><i style="background:#7c5cff;"></i>+$${Math.round(acc.open_target_3r).toLocaleString()} 3R Target</span>
        </div>
      </div>
    </div>
  `;

  // Row 2: Equity Return Spline Card + Signature Solid Electric Violet Best Strategy Card
  const curveVals = curve.map((p) => Number(p.equity || 18000));
  const lastCurveLbl = curve.length ? curve[curve.length - 1].label : "Live";
  const pnlSign = acc.total_pnl >= 0 ? "+" : "-";
  const pnlAbs = Math.abs(acc.total_pnl).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const bestPnl = Number(best.total_pnl || 0);
  const bestSign = bestPnl >= 0 ? "+" : "-";
  const bestAbs = Math.abs(bestPnl).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const bestBadge = best.win_rate_pct !== null && best.win_rate_pct !== undefined
    ? `${best.win_rate_pct}% Win`
    : `${best.trades_count || 0} Trades`;

  document.getElementById("t5kBentoBottom").innerHTML = `
    <div class="t5k-card">
      <div class="t5k-card-head">
        <span class="t5k-card-title">Portfolio Return (Real Market)</span>
        <span style="font-size:12px;color:#94a3b8;">Risk 1R: $${acc.open_risk_1r} &rarr; TP 3R: +$${acc.open_target_3r}</span>
      </div>
      <div style="display:grid;grid-template-columns:165px 1fr;gap:14px;align-items:end;">
        <div>
          <div class="t5k-big-num">${pnlSign}$${pnlAbs}</div>
          <div style="margin-top:8px;">
            <span class="${acc.total_pnl >= 0 ? "t5k-delta-pos" : "t5k-delta-neg"}">${acc.total_pnl >= 0 ? "&#8593;" : "&#8595;"} ${acc.total_return_pct >= 0 ? "+" : ""}${acc.total_return_pct}%</span>
          </div>
        </div>
        <div>
          ${t5kBuildSplineSvg(curveVals, "#0a84ff", "rgba(10, 132, 255, 0.16)", "#0a84ff", lastCurveLbl)}
        </div>
      </div>
    </div>

    <div class="t5k-card-violet">
      <div class="t5k-card-head" style="margin-bottom:10px;">
        <span style="font-size:15px;font-weight:700;color:#ffffff;">#1 Strategy: ${best.strategy_name || "Pending Trades"}</span>
        <span style="font-size:12px;color:rgba(255,255,255,0.85);">3:1 Leaderboard &rsaquo;</span>
      </div>
      <div style="display:grid;grid-template-columns:175px 1fr;gap:14px;align-items:end;">
        <div>
          <div style="font-size:32px;font-weight:800;letter-spacing:-0.04em;color:#ffffff;">${bestSign}$${bestAbs}</div>
          <div style="margin-top:8px;display:flex;gap:6px;align-items:center;">
            <span class="t5k-delta-white">${bestBadge}</span>
            ${best.avg_r_multiple !== null && best.avg_r_multiple !== undefined ? `<span class="t5k-delta-white">${best.avg_r_multiple > 0 ? "+" : ""}${best.avg_r_multiple}R avg</span>` : ""}
          </div>
        </div>
        <div>
          ${t5kBuildSplineSvg(curveVals, "#ffffff", "rgba(255, 255, 255, 0.14)", "#ffffff", best.trades_count ? `${best.trades_count}T` : "Live")}
        </div>
      </div>
    </div>
  `;

  // Row 3: Monthly Growth (%) Diagram
  const months = payload.monthly_growth || [];
  const monthlyBox = document.getElementById("t5kMonthlyDiagram");
  if (monthlyBox) {
    const maxAbsPct = Math.max(10, ...months.map((m) => Math.abs(Number(m.growth_pct || 0))));
    const curMonth = months[months.length - 1] || { label: "Current", growth_pct: acc.total_return_pct || 0, net_pnl: acc.total_pnl || 0 };
    const monthBarsHtml = months
      .map((m) => {
        const gp = Number(m.growth_pct || 0);
        const cls = gp > 0 ? "pos" : gp < 0 ? "neg" : "flat";
        const barH = Math.max(18, Math.min(100, Math.round((Math.abs(gp) / maxAbsPct) * 86) + 14));
        const gpStr = `${gp > 0 ? "+" : ""}${gp.toFixed(2)}%`;
        const pnlStr = `${m.net_pnl >= 0 ? "+" : "-"}$${Math.abs(m.net_pnl).toFixed(0)}`;
        return `
          <div class="t5k-month-col" title="${m.label}: Start $${m.starting_equity} → End $${m.ending_equity} (${gpStr})">
            <span class="t5k-month-pct ${cls}">${gpStr}</span>
            <div class="t5k-month-track">
              <div class="t5k-month-bar ${cls}" style="height:${barH}%;">${m.trades_count}T</div>
            </div>
            <div class="t5k-month-lbl">${m.label}</div>
            <div class="t5k-month-sub">${pnlStr} · ${m.wins}W/${m.losses}L</div>
          </div>`;
      })
      .join("");

    monthlyBox.innerHTML = `
      <div class="t5k-month-head">
        <div>
          <span class="t5k-card-title">Monthly Growth (%) Diagram — $18K Equal 6-Strategy Challenge</span>
          <div style="font-size:12px;color:#94a3b8;margin-top:2px;">Each strategy sleeve targets $${Number(acc.sleeve_target_usd || 3000).toLocaleString()} equally (${acc.max_positions || 18} slots &middot; $1,000 slice/company); freed cash always refills the lowest-funded sleeve first.</div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <span class="${Number(curMonth.growth_pct || 0) >= 0 ? "t5k-delta-pos" : "t5k-delta-neg"}">${curMonth.label}: ${Number(curMonth.growth_pct || 0) >= 0 ? "+" : ""}${Number(curMonth.growth_pct || 0).toFixed(2)}%</span>
          <span class="t5k-chip-link">Cumulative: ${acc.total_return_pct >= 0 ? "+" : ""}${acc.total_return_pct}%</span>
        </div>
      </div>
      <div class="t5k-month-grid">${monthBarsHtml}</div>
    `;
  }

  // Strategy Benchmark Leaderboard Table
  const sBody = document.getElementById("t5kStrategyBody");
  sBody.innerHTML = strats
    .map((s, idx) => {
      const wrText = s.win_rate_pct !== null ? `${s.win_rate_pct}%` : "Pending";
      const avgR = s.avg_r_multiple !== null ? `${s.avg_r_multiple > 0 ? "+" : ""}${s.avg_r_multiple}R` : "—";
      const tgtUsd = Number(s.target_budget || acc.sleeve_target_usd || 3000);
      const remUsd = Math.max(0, Number(s.remaining_budget ?? Math.max(0, tgtUsd - Number(s.allocated_capital || 0))));
      const tgtCell = Number(s.allocated_capital || 0) >= tgtUsd
        ? `<span class="text-emerald">FULL ($${Math.round(tgtUsd).toLocaleString()})</span>`
        : `$${Math.round(tgtUsd).toLocaleString()} <span class="muted" style="font-size:10.5px;">(+$${Math.round(remUsd).toLocaleString()})</span>`;
      return `
        <tr>
          <td class="mono"><strong>#${idx + 1}</strong></td>
          <td><span class="badge ${t5kStrategyBadgeClass(s.strategy_name)}">${s.strategy_name}</span></td>
          <td class="num mono">${s.trades_count}</td>
          <td class="num mono">${s.open_count}</td>
          <td class="num mono text-emerald">${s.wins}</td>
          <td class="num mono text-rose">${s.losses}</td>
          <td class="num mono"><strong>${wrText}</strong></td>
          <td class="num mono">$${Number(s.allocated_capital).toLocaleString()}</td>
          <td class="num mono">${tgtCell}</td>
          <td class="num mono ${s.realized_pnl >= 0 ? "text-emerald" : "text-rose"}">${s.realized_pnl >= 0 ? "+" : "-"}$${Math.abs(s.realized_pnl).toFixed(2)}</td>
          <td class="num mono ${s.unrealized_pnl >= 0 ? "text-emerald" : "text-rose"}">${s.unrealized_pnl >= 0 ? "+" : "-"}$${Math.abs(s.unrealized_pnl).toFixed(2)}</td>
          <td class="num mono ${s.total_pnl >= 0 ? "text-emerald" : "text-rose"}"><strong>${s.total_pnl >= 0 ? "+" : "-"}$${Math.abs(s.total_pnl).toFixed(2)}</strong></td>
          <td class="num mono">${avgR}</td>
          <td class="num mono">${s.profit_factor ?? "—"}</td>
        </tr>`;
    })
    .join("");

  // Executed & Open Trades Table (Filtered by Strategy Label & Status)
  let filtered = trades;
  if (state.test5kFilterStrategy !== "ALL") {
    filtered = filtered.filter((t) => t.strategy_name === state.test5kFilterStrategy);
  }
  if (state.test5kFilterStatus !== "ALL") {
    filtered = filtered.filter((t) => t.status === state.test5kFilterStatus);
  }
  const tBody = document.getElementById("t5kTradesBody");
  if (!filtered.length) {
    tBody.innerHTML = `<tr><td colspan="14" class="empty-state">No Test 5K trades match this filter yet. Click "+ Execute 3:1 Trades" above to deploy capital.</td></tr>`;
    return;
  }

  tBody.innerHTML = filtered
    .map((t) => {
      const isOpen = t.status === "OPEN";
      const livePx = isOpen ? t.current_price : t.exit_price;
      const pnl = Number(isOpen ? t.unrealized_pnl : t.realized_pnl) || 0;
      const liveRetPct = t.entry_price > 0 && livePx ? (((livePx - t.entry_price) / t.entry_price) * 100).toFixed(2) : "0.00";
      const rTxt = isOpen
        ? `${Number(liveRetPct) >= 0 ? "+" : ""}${liveRetPct}%`
        : `${t.r_multiple > 0 ? "+" : ""}${t.r_multiple}R (${t.return_pct > 0 ? "+" : ""}${t.return_pct}%)`;
      const stBadge =
        t.status === "CLOSED_TP"
          ? `<span class="badge badge-pass">CLOSED TP (+3R)</span>`
          : t.status === "CLOSED_SL"
          ? `<span class="badge badge-fail">CLOSED SL (-1R)</span>`
          : t.status === "CLOSED_MANUAL"
          ? `<span class="badge badge-tbd">CLOSED MANUAL</span>`
          : `<span class="badge badge-buy">OPEN (LIVE)</span>`;
      const openedShort = (t.opened_at || "").replace("T", " ").replace("Z", "").slice(0, 16);
      return `
        <tr>
          <td class="mono muted">#${t.id}</td>
          <td><div class="ticker-cell"><strong>${t.ticker}</strong><span class="sub" style="max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${t.company_name || ""}</span></div></td>
          <td>
            <span class="badge ${t5kStrategyBadgeClass(t.strategy_name)}">${t.strategy_name}</span>
            <div class="muted" style="font-size:10px;max-width:170px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${t.strategy_detail || ""}">${t.strategy_detail || ""}</div>
          </td>
          <td>${stBadge}</td>
          <td class="num mono">$${Number(t.entry_price).toFixed(2)}</td>
          <td class="num mono"><strong>$${Number(livePx || t.entry_price).toFixed(2)}</strong></td>
          <td class="num mono text-rose">$${Number(t.stop_loss).toFixed(2)}</td>
          <td class="num mono text-emerald">$${Number(t.take_profit).toFixed(2)}</td>
          <td class="num mono">${Number(t.shares).toFixed(2)}</td>
          <td class="num mono">$${Number(t.allocated_capital).toFixed(0)}</td>
          <td class="num mono ${pnl >= 0 ? "text-emerald" : "text-rose"}"><strong>${pnl >= 0 ? "+" : "-"}$${Math.abs(pnl).toFixed(2)}</strong></td>
          <td class="num mono ${pnl >= 0 ? "text-emerald" : "text-rose"}">${rTxt}</td>
          <td class="mono muted" style="font-size:11px;">${openedShort}</td>
          <td>
            ${
              isOpen
                ? t.can_sell_now === false
                  ? `<button class="ctrl-btn" disabled title="T+1 Settlement Rule: Bought today (${t.opened_ny_date || ""}), eligible to sell starting ${t.earliest_exit_date || "next day"}" style="padding:4px 9px;font-size:10.5px;opacity:0.65;cursor:not-allowed;">T+1 (${(t.earliest_exit_date || "").slice(5)})</button>`
                  : `<button class="ctrl-btn t5k-close-btn" data-t5kid="${t.id}" style="padding:4px 9px;font-size:11px;">Close</button>`
                : `<span class="muted" style="font-size:11px;">Settled</span>`
            }
          </td>
        </tr>`;
    })
    .join("");

  tBody.querySelectorAll(".t5k-close-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      const id = b.dataset.t5kid;
      b.disabled = true;
      b.textContent = "Closing...";
      try {
        const res = await apiFetch(`/api/test5k/trades/${id}/close`, { method: "POST" });
        state.test5kData = res.dashboard;
        renderTest5kDashboard(res.dashboard);
        showToast(`Closed Test 5K trade #${id} at live market price.`);
      } catch (err) {
        showToast(`Close failed: ${err.message}`);
        b.disabled = false;
        b.textContent = "Close";
      }
    });
  });
}

async function loadTest5kDashboard(syncOnFirst = false) {
  try {
    const data = await apiFetch(syncOnFirst ? "/api/test5k/sync" : "/api/test5k", {
      method: syncOnFirst ? "POST" : "GET",
    });
    state.test5kData = data;
    renderTest5kDashboard(data);
  } catch (err) {
    showToast(`Test 5K load failed: ${err.message}`);
  }
}

document.getElementById("btnTest5kRun").addEventListener("click", async () => {
  const btn = document.getElementById("btnTest5kRun");
  btn.disabled = true;
  btn.textContent = "Executing 3:1 Trades...";
  try {
    const data = await apiFetch("/api/test5k/run", { method: "POST" });
    state.test5kData = data;
    renderTest5kDashboard(data);
    if (data.agent && data.agent.market_open === false) {
      showToast(`Market ${data.agent.market_session} — Agent smartly queued to execute after ${data.agent.next_market_open} market open.`);
    } else {
      showToast(data.agent?.last_action_summary || "Test 5K cycle completed.");
    }
  } catch (err) {
    showToast(`Test 5K cycle error: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "+ Execute 3:1 Trades";
  }
});

document.getElementById("btnTest5kSync").addEventListener("click", async () => {
  const btn = document.getElementById("btnTest5kSync");
  btn.disabled = true;
  btn.textContent = "Syncing...";
  try {
    const data = await apiFetch("/api/test5k/sync", { method: "POST" });
    state.test5kData = data;
    renderTest5kDashboard(data);
    showToast("Live market prices & SL/TP checks updated.");
  } catch (err) {
    showToast(`Sync error: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Sync Live Prices";
  }
});

document.getElementById("t5kExitProfileSelect")?.addEventListener("change", async (e) => {
  try {
    const data = await apiFetch("/api/test5k/settings", {
      method: "PATCH",
      body: JSON.stringify({ exit_profile: e.target.value }),
    });
    state.test5kData = data;
    renderTest5kDashboard(data);
    showToast(`$10K Bot exit rule switched to ${e.target.selectedOptions[0]?.textContent || e.target.value}`);
  } catch (err) {
    showToast(`Failed saving exit rule: ${err.message}`);
  }
});

document.getElementById("btnTest5kAutoToggle").addEventListener("click", async () => {
  const cur = Boolean(state.test5kData?.agent?.auto_enabled);
  try {
    const data = await apiFetch("/api/test5k/settings", {
      method: "PATCH",
      body: JSON.stringify({ auto_enabled: !cur }),
    });
    state.test5kData = data;
    renderTest5kDashboard(data);
    showToast(`Test 5K Auto-Trade turned ${!cur ? "ON" : "OFF"}.`);
  } catch (err) {
    showToast(`Failed toggling Auto-Trade: ${err.message}`);
  }
});

document.getElementById("btnTest5kReset").addEventListener("click", async () => {
  if (!confirm("Restart the $18,000 Monthly Challenge ($3,000 × 6 Equal Strategies)? (Resets bot trades cleanly to $18,000 while keeping your Personal & Macro Long Journal history.)")) return;
  try {
    const data = await apiFetch("/api/test5k/reset", { method: "POST" });
    state.test5kData = data;
    renderTest5kDashboard(data);
    showToast("Test 18K account reset cleanly to $18,000.00 ($3,000 × 6 strategies).");
  } catch (err) {
    showToast(`Reset error: ${err.message}`);
  }
});

document.getElementById("btnTest5kOrder").addEventListener("click", async () => {
  const sym = (document.getElementById("t5kOrderSym").value || "").trim().toUpperCase();
  const strat = document.getElementById("t5kOrderStrategy").value;
  if (!sym) return;
  const btn = document.getElementById("btnTest5kOrder");
  btn.disabled = true;
  btn.textContent = "Opening...";
  try {
    const res = await apiFetch("/api/test5k/execute", {
      method: "POST",
      body: JSON.stringify({ symbol: sym, strategy_name: strat, entry_mode: "market" }),
    });
    state.test5kData = res.dashboard;
    renderTest5kDashboard(res.dashboard);
    showToast(`Opened 3:1 ${res.trade.strategy_name} trade on ${sym} @ $${res.trade.entry_price}`);
  } catch (err) {
    showToast(`Order blocked: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Open 3:1 Demo Trade";
  }
});

document.getElementById("t5kFilterStrategy").addEventListener("change", (e) => {
  state.test5kFilterStrategy = e.target.value;
  if (state.test5kData) renderTest5kDashboard(state.test5kData);
});
bindPillGroup("t5kStatusPills", "t5kstatus", "test5kFilterStatus", () => {
  if (state.test5kData) renderTest5kDashboard(state.test5kData);
});

// Live auto-refresh every 30s while viewing Test 5K Demo or Joint Journal
setInterval(() => {
  if (state.activeTab === "test5k" && document.visibilityState === "visible") {
    loadTest5kDashboard(false);
  } else if (state.activeTab === "journal" && document.visibilityState === "visible") {
    loadJointJournal(false);
  }
}, 30000);

// =========================================================================
// JOINT TRADING JOURNAL (MY TRADES VS AGENT TRADES + 2 COMPARISON CHARTS)
// =========================================================================
function renderCohortChartSvg(containerId, cohort, accentColor, metric) {
  const box = document.getElementById(containerId);
  const series = cohort?.series || [];
  const tradePts = series.filter((p) => p.seq > 0);
  if (!tradePts.length) {
    box.innerHTML = `<div style="height:190px;display:flex;align-items:center;justify-content:center;color:var(--text-muted);font-size:12.5px;text-align:center;padding:16px;">No trades recorded yet in this cohort. Add a trade below to plot cumulative curve &amp; per-trade outcome bars.</div>`;
    return;
  }

  const w = 540, h = 210, pl = 48, pr = 18, pt = 20, pb = 30;
  const pw = w - pl - pr, ph = h - pt - pb;
  const isR = metric === "r";
  const cumVals = series.map((p) => (isR ? p.r_cum : p.cum_pnl));
  const barVals = tradePts.map((p) => (isR ? p.r_val : p.trade_pnl));
  const allVals = [0, ...cumVals, ...barVals];
  let minV = Math.min(...allVals);
  let maxV = Math.max(...allVals);
  if (Math.abs(maxV - minV) < 1e-6) {
    maxV = minV + (isR ? 3 : 50);
    minV = minV - (isR ? 1 : 20);
  } else {
    const pad = (maxV - minV) * 0.16;
    maxV += pad;
    minV -= pad;
  }

  const yMap = (v) => pt + (1 - (v - minV) / (maxV - minV)) * ph;
  const xMap = (seq) => pl + (seq / Math.max(1, series.length - 1)) * pw;
  const zeroY = yMap(0);
  const barW = Math.min(24, Math.max(8, (pw / Math.max(2, series.length)) * 0.45));

  let svg = `<svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none">`;
  // Horizontal grid + labels
  for (let i = 0; i <= 4; i++) {
    const v = minV + ((maxV - minV) * i) / 4;
    const yy = yMap(v);
    const lbl = isR ? `${v >= 0 ? "+" : ""}${v.toFixed(1)}R` : `${v >= 0 ? "+" : "-"}$${Math.abs(v).toFixed(0)}`;
    svg += `<line x1="${pl}" y1="${yy.toFixed(1)}" x2="${pl + pw}" y2="${yy.toFixed(1)}" stroke="rgba(148,163,184,0.1)" stroke-width="1"/>`;
    svg += `<text x="${pl - 6}" y="${(yy + 3).toFixed(1)}" text-anchor="end" font-size="9.5" font-family="var(--font-mono)" fill="#8b9bb4">${lbl}</text>`;
  }
  // Zero baseline
  svg += `<line x1="${pl}" y1="${zeroY.toFixed(1)}" x2="${pl + pw}" y2="${zeroY.toFixed(1)}" stroke="rgba(148,163,184,0.32)" stroke-dasharray="4 4" stroke-width="1"/>`;

  // Individual trade bars (green >= 0, rose < 0)
  tradePts.forEach((p) => {
    const val = isR ? p.r_val : p.trade_pnl;
    const cx = xMap(p.seq);
    const yVal = yMap(val);
    const yTop = Math.min(zeroY, yVal);
    const bh = Math.max(2, Math.abs(yVal - zeroY));
    const col = val >= 0 ? "rgba(16, 185, 129, 0.34)" : "rgba(244, 63, 94, 0.34)";
    svg += `<rect x="${(cx - barW / 2).toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${bh.toFixed(1)}" rx="3" fill="${col}"/>`;
  });

  // Cumulative line + area
  const linePts = series.map((p) => `${xMap(p.seq).toFixed(1)},${yMap(isR ? p.r_cum : p.cum_pnl).toFixed(1)}`).join(" ");
  const firstX = xMap(0).toFixed(1);
  const lastX = xMap(series.length - 1).toFixed(1);
  svg += `<polygon points="${firstX},${zeroY.toFixed(1)} ${linePts} ${lastX},${zeroY.toFixed(1)}" fill="${accentColor}" fill-opacity="0.12"/>`;
  svg += `<polyline points="${linePts}" fill="none" stroke="${accentColor}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>`;

  // Data nodes + X-axis labels
  series.forEach((p, idx) => {
    const cx = xMap(p.seq);
    const cy = yMap(isR ? p.r_cum : p.cum_pnl);
    const showLbl = series.length <= 12 || idx === 0 || idx === series.length - 1 || idx % Math.ceil(series.length / 8) === 0;
    if (p.seq > 0) {
      const nodeCol = (isR ? p.r_val : p.trade_pnl) >= 0 ? "#10b981" : "#f43f5e";
      const sideTxt = p.side ? `${p.side} ` : "";
      const grdTxt = p.execution_grade ? ` [${p.execution_grade}]` : "";
      svg += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="4" fill="#0b111e" stroke="${nodeCol}" stroke-width="2.2"><title>#${p.seq} ${sideTxt}${p.ticker}${grdTxt} (${p.strategy_name}): ${isR ? `${p.r_val}R (Cum ${p.r_cum}R)` : `$${p.trade_pnl} (Cum $${p.cum_pnl})`}</title></circle>`;
    }
    if (showLbl) {
      svg += `<text x="${cx.toFixed(1)}" y="${h - 8}" text-anchor="middle" font-size="9.5" font-family="var(--font-mono)" fill="#94a3b8">${p.label}</text>`;
    }
  });
  svg += `</svg>`;
  box.innerHTML = svg;
}

function escHtml(v) {
  return String(v ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatPfValue(c) {
  if (c?.profit_factor !== null && c?.profit_factor !== undefined) return Number(c.profit_factor).toFixed(2);
  if ((c?.gross_win || 0) > 0 && (c?.gross_loss || 0) === 0) return "∞";
  return "—";
}

function calc3to1Tp(entry, sl, side) {
  if (!(entry > 0) || !(sl > 0)) return null;
  if (side === "SHORT" && sl > entry) return Math.max(0.01, entry - 3.0 * (sl - entry));
  if (side !== "SHORT" && entry > sl) return entry + 3.0 * (entry - sl);
  return null;
}

function gradeBadgeHtml(grade) {
  if (!grade) return `<span class="muted" style="font-size:10.5px;">—</span>`;
  const g = grade.toUpperCase();
  const cls = g.startsWith("A") ? "badge-grade-a" : g === "B" ? "badge-grade-b" : g === "C" ? "badge-grade-c" : "badge-grade-bad";
  return `<span class="badge ${cls}">${escHtml(g)}</span>`;
}

function psyBadgeHtml(emotion) {
  if (!emotion) return "";
  const low = emotion.toLowerCase();
  const cls =
    low.includes("fomo") || low.includes("revenge") || low.includes("greedy")
      ? "badge-psy-bad"
      : low.includes("hesitant")
      ? "badge-psy-warn"
      : "badge-psy-good";
  return `<span class="badge ${cls}" style="font-size:10px;">${escHtml(emotion)}</span>`;
}

function renderProBreakdownCard(title, subtitle, items) {
  const rowsHtml =
    items && items.length
      ? items
          .slice(0, 6)
          .map((item) => {
            const p = Number(item.total_pnl || 0);
            const wrTxt = item.win_rate_pct !== null && item.win_rate_pct !== undefined ? `${item.win_rate_pct}% WR` : `${item.trades_count}tr`;
            return `
              <div class="journal-pro-row">
                <div style="min-width:0;">
                  <strong style="color:#e2e8f0;">${escHtml(item.tag)}</strong>
                  <span class="muted mono" style="font-size:10.5px;margin-left:6px;">${item.trades_count}tr · ${wrTxt}</span>
                </div>
                <span class="mono ${p >= 0 ? "text-emerald" : "text-rose"}" style="font-weight:700;white-space:nowrap;">${p >= 0 ? "+" : "-"}$${Math.abs(p).toFixed(2)}</span>
              </div>`;
          })
          .join("")
      : `<div class="muted" style="font-size:11.5px;padding:8px 0;">No tagged trades yet — tag or edit trades below.</div>`;

  return `
    <div class="card journal-pro-card">
      <div>
        <h4>${title}</h4>
        <div class="muted" style="font-size:11px;margin-top:2px;">${subtitle}</div>
      </div>
      <div style="display:flex;flex-direction:column;gap:6px;">${rowsHtml}</div>
    </div>`;
}

function renderPriceJourneyVisual(t, livePx) {
  const entry = Number(t.entry_price || 0);
  const sl = Number(t.stop_loss || 0);
  const tp = Number(t.take_profit || 0);
  const px = Number(livePx || entry);
  const isShort = (t.side || "LONG").toUpperCase() === "SHORT";
  const span = Math.max(0.01, Math.abs(tp - sl));
  const rawPct = isShort ? ((sl - px) / span) * 100 : ((px - sl) / span) * 100;
  const pct = Math.max(4, Math.min(96, Math.round(rawPct)));
  const entryPct = isShort ? ((sl - entry) / span) * 100 : ((entry - sl) / span) * 100;
  const fillCls = px === entry ? "sky" : isShort ? (px < entry ? "pos" : "neg") : (px > entry ? "pos" : "neg");
  return `
    <div style="min-width:192px;">
      <div style="display:flex;justify-content:space-between;gap:8px;font-size:10.5px;color:#94a3b8;margin-bottom:3px;white-space:nowrap;">
        <span>Stop <strong class="text-rose">$${sl.toFixed(0)}</strong></span>
        <span style="color:#fff;">Now <strong>$${px.toFixed(2)}</strong></span>
        <span>Goal <strong class="text-emerald">$${tp.toFixed(0)}</strong></span>
      </div>
      <div class="viz-meter-track" style="height:7px;margin-top:0;position:relative;" title="Entry $${entry.toFixed(2)} · ${Number(t.shares || 0).toFixed(2)} shares">
        <div class="viz-meter-fill ${fillCls}" style="width:${pct}%;"></div>
      </div>
      <div class="muted" style="font-size:10px;margin-top:2px;">Entry $${entry.toFixed(2)} (${Math.round(entryPct)}% mark)</div>
    </div>`;
}

function renderJointJournalKpis(data) {
  const u = data?.user || {};
  const a = data?.agent || {};
  const s = data?.suggested || {};
  const uSign = (u.total_pnl || 0) >= 0 ? "+" : "-";
  const aSign = (a.total_pnl || 0) >= 0 ? "+" : "-";
  const sSign = (s.total_pnl || 0) >= 0 ? "+" : "-";
  const uWr = u.win_rate_pct !== null && u.win_rate_pct !== undefined ? u.win_rate_pct : u.total_pnl > 0 ? 75 : 30;
  const aWr = a.win_rate_pct !== null && a.win_rate_pct !== undefined ? a.win_rate_pct : a.total_pnl >= 0 ? 60 : 40;
  const sWr = s.win_rate_pct !== null && s.win_rate_pct !== undefined ? s.win_rate_pct : s.total_pnl >= 0 ? 65 : 40;
  const uStatusWord = u.trades_count ? (u.total_pnl >= 0 ? "Profitable Pace" : "Controlled Risk") : "Ready to Log";
  const aStatusWord = a.total_pnl >= 0 ? "Ahead of Challenge" : "Early Swing Fluctuation";
  const sStatusWord = s.trades_count ? (s.total_pnl >= 0 ? "Macro Tailwind Working" : "Tracking Pullback") : "Press Suggest Macro Longs";

  document.getElementById("journalKpiRow").innerHTML = `
    <div class="kpi-box">
      <div class="kpi-top">
        <span>Diagram 1 · Your Trades</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num ${(u.total_pnl || 0) >= 0 ? "text-emerald" : "text-rose"}">${uSign}$${Math.abs(u.total_pnl || 0).toFixed(2)}</span>
        <span class="delta-pill ${(u.total_pnl || 0) >= 0 ? "pos" : "neg"}">${uStatusWord}</span>
      </div>
      <div class="viz-meter-track"><div class="viz-meter-fill violet" style="width:${Math.max(12, uWr)}%;"></div></div>
      <div class="kpi-sub">${u.trades_count || 0} personal trades · Profit Factor ${formatPfValue(u)}</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-top">
        <span>Diagram 2 · $18K Bot</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num ${(a.total_pnl || 0) >= 0 ? "text-emerald" : "text-rose"}">${aSign}$${Math.abs(a.total_pnl || 0).toFixed(2)}</span>
        <span class="delta-pill ${(a.total_pnl || 0) >= 0 ? "pos" : "neg"}">${data.unique_companies_agent || 0} Companies</span>
      </div>
      <div class="viz-meter-track"><div class="viz-meter-fill ${a.total_pnl >= 0 ? "pos" : "amber"}" style="width:${Math.max(15, aWr)}%;"></div></div>
      <div class="kpi-sub">${aStatusWord} · Strictly 1 stock per company</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-top">
        <span>Diagram 3 · Macro Long Agent</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num ${(s.total_pnl || 0) >= 0 ? "text-emerald" : "text-rose"}">${sSign}$${Math.abs(s.total_pnl || 0).toFixed(2)}</span>
        <span class="delta-pill blue">${s.trades_count || 0} Long Picks</span>
      </div>
      <div class="viz-meter-track"><div class="viz-meter-fill sky" style="width:${Math.max(15, sWr)}%;"></div></div>
      <div class="kpi-sub">${sStatusWord}</div>
    </div>
    <div class="kpi-box">
      <div class="kpi-top">
        <span>Leading Portfolio &amp; Safety</span>
        <span class="kpi-ico"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg></span>
      </div>
      <div class="kpi-mid">
        <span class="kpi-num" style="font-size:20px;">${data?.leader || "TIED"}</span>
        <span class="delta-pill pos">${Number(a.max_drawdown_pct || 0) <= 5 ? "Low Risk Drawdown" : `${a.max_drawdown_pct}% Drawdown`}</span>
      </div>
      <div class="viz-meter-track"><div class="viz-meter-fill pos" style="width:${Math.max(18, 100 - Math.min(80, Number(a.max_drawdown_pct || 0) * 5))}%;"></div></div>
      <div class="kpi-sub">Every trade backed by S&amp;P 500 &amp; multi-engine reasoning</div>
    </div>
  `;
}

function mergeBreakdown(listArr) {
  const map = new Map();
  listArr.flat().forEach((row) => {
    const cur = map.get(row.tag) || { tag: row.tag, trades_count: 0, closed_count: 0, wins: 0, losses: 0, total_pnl: 0 };
    cur.trades_count += row.trades_count || 0;
    cur.closed_count += row.closed_count || 0;
    cur.wins += row.wins || 0;
    cur.losses += row.losses || 0;
    cur.total_pnl = Number((cur.total_pnl + Number(row.total_pnl || 0)).toFixed(2));
    cur.win_rate_pct = cur.closed_count ? Number(((cur.wins / cur.closed_count) * 100).toFixed(1)) : null;
    map.set(row.tag, cur);
  });
  return Array.from(map.values()).sort((x, y) => y.total_pnl - x.total_pnl);
}

function renderJointJournal(data) {
  if (!data) return;
  if (data.macro_env) renderMacroPulseBanner("journalMacroBanner", data.macro_env);
  renderJointJournalKpis(data);
  const u = data.user || {};
  const a = data.agent || {};
  const s = data.suggested || {};
  const isR = state.journalMetric === "r";

  const totalCount = (u.trades_count || 0) + (a.trades_count || 0) + (s.trades_count || 0);
  document.getElementById("navJournalBadge").textContent = `${totalCount} · 3D`;
  document.getElementById("jUserChartStat").textContent = u.trades_count ? `${u.trades_count} trades · ${u.wins || 0} wins` : "No personal trades yet";
  document.getElementById("jAgentChartStat").textContent = `${a.trades_count || 0} trades · ${data.unique_companies_agent || 0} companies`;
  document.getElementById("jSuggestChartStat").textContent = `${s.trades_count || 0} long picks · ${data.unique_companies_suggested || 0} companies`;

  document.getElementById("jUserChartSub").textContent = u.trades_count ? `Profit Factor ${formatPfValue(u)} · Safe pullback ${u.max_drawdown_pct || 0}%` : "Add your trade below";
  const aMfeTxt = a.avg_mfe_r != null ? ` · Avg MFE +${a.avg_mfe_r}R · ${a.be_protected_count || 0} BE Lock` : "";
  document.getElementById("jAgentChartSub").textContent = `$18K Challenge ($3K × 6 Equal) · Max pullback ${a.max_drawdown_pct || 0}%${aMfeTxt}`;
  document.getElementById("jSuggestChartSub").textContent = s.trades_count ? `SPX500 & Economic News Longs · Max pullback ${s.max_drawdown_pct || 0}%` : "Click Suggest Macro Longs above";

  const setChartTot = (elId, cohort) => {
    const el = document.getElementById(elId);
    if (!el) return;
    el.textContent = isR ? `${cohort.total_r >= 0 ? "+" : ""}${cohort.total_r || 0}R` : `${(cohort.total_pnl || 0) >= 0 ? "+" : "-"}$${Math.abs(cohort.total_pnl || 0).toFixed(2)}`;
    el.className = (cohort.total_pnl || 0) >= 0 ? "text-emerald" : "text-rose";
  };
  setChartTot("jUserChartTotal", u);
  setChartTot("jAgentChartTotal", a);
  setChartTot("jSuggestChartTotal", s);

  renderCohortChartSvg("journalUserChart", u, "#8b5cf6", state.journalMetric);
  renderCohortChartSvg("journalAgentChart", a, "#10b981", state.journalMetric);
  renderCohortChartSvg("journalSuggestedChart", s, "#38bdf8", state.journalMetric);

  // Pro Edge Breakdown (Filtered across active cohorts)
  const useU = state.journalRole === "ALL" || state.journalRole === "USER";
  const useA = state.journalRole === "ALL" || state.journalRole === "AGENT";
  const useS = state.journalRole === "ALL" || state.journalRole === "SUGGESTED";
  const setups = mergeBreakdown([useU ? u.setup_breakdown || [] : [], useA ? a.setup_breakdown || [] : [], useS ? s.setup_breakdown || [] : []]);
  const grades = mergeBreakdown([useU ? u.grade_breakdown || [] : [], useA ? a.grade_breakdown || [] : [], useS ? s.grade_breakdown || [] : []]);
  const emotions = mergeBreakdown([useU ? u.emotion_breakdown || [] : [], useA ? a.emotion_breakdown || [] : [], useS ? s.emotion_breakdown || [] : []]);
  document.getElementById("journalProBreakdown").innerHTML =
    renderProBreakdownCard("What Setups Work Best", "Clear summary of net result by setup pattern", setups) +
    renderProBreakdownCard("Trade Execution Quality", "Performance grouped by your A+ to F self-grade", grades) +
    renderProBreakdownCard("Mindset & Discipline Check", "Comparing Calm planned entries against FOMO or Hesitation", emotions);

  // Unified Table
  let rows = data.trades || [];
  if (state.journalRole !== "ALL") rows = rows.filter((r) => r.trader_role === state.journalRole);
  if (state.journalStatus === "OPEN") rows = rows.filter((r) => r.status === "OPEN");
  if (state.journalStatus === "CLOSED") rows = rows.filter((r) => r.status !== "OPEN");

  const tbody = document.getElementById("journalTradesBody");
  if (!rows.length) {
    tbody.innerHTML = `<tr><td colspan="10" class="empty-state">No trades matching current filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = rows
    .map((t) => {
      const role = (t.trader_role || "AGENT").toUpperCase();
      const isUser = role === "USER";
      const isSuggested = role === "SUGGESTED";
      const isOpen = t.status === "OPEN";
      const side = (t.side || "LONG").toUpperCase();
      const livePx = isOpen ? t.current_price : t.exit_price;
      const pnl = Number(isOpen ? t.unrealized_pnl : t.realized_pnl) || 0;
      const riskPs = Math.max(0.01, side === "SHORT" ? Number(t.stop_loss) - Number(t.entry_price) : Number(t.entry_price) - Number(t.stop_loss));
      const rawDelta = livePx ? (side === "SHORT" ? Number(t.entry_price) - livePx : livePx - Number(t.entry_price)) : 0;
      const liveR = livePx ? (rawDelta / riskPs).toFixed(2) : "0.00";
      const rHuman = isOpen
        ? `${Number(liveR) >= 0 ? "+" : ""}${liveR}x Risk`
        : `${t.return_pct > 0 ? "+" : ""}${t.return_pct}% (${t.r_multiple > 0 ? "+" : ""}${t.r_multiple}x Risk)`;
      const stBadge =
        t.status === "CLOSED_TP"
          ? `<span class="badge badge-pass">Target Hit (+3x)</span>`
          : t.status === "CLOSED_SL"
          ? `<span class="badge badge-fail">Stop Hit (-1x)</span>`
          : t.status === "CLOSED_MANUAL"
          ? `<span class="badge badge-tbd">Closed Manually</span>`
          : `<span class="badge badge-buy">Active Trade</span>`;

      const cohortBadge = isUser
        ? `<span class="badge badge-trader-you">YOU</span>`
        : isSuggested
        ? `<span class="badge badge-trader-suggested">MACRO LONG</span>`
        : `<span class="badge badge-trader-agent">$18K BOT</span>`;

      const setupSub = t.setup_tag ? `<div class="muted" style="font-size:10.5px;margin-top:3px;">${escHtml(t.setup_tag)}</div>` : "";
      const whyTxt = t.why_taken || t.notes || t.strategy_detail || "Multi-strategy 3:1 trade plan";
      const lessonSub = t.lessons ? `<div style="font-size:10.5px;color:#93c5fd;margin-top:4px;"><strong>Lesson:</strong> ${escHtml(t.lessons)}</div>` : "";

      const editBtn = `<button class="ctrl-btn j-edit-btn" data-jid="${t.id}" style="padding:4px 8px;font-size:11px;" title="${isUser ? "Edit Trade" : "Read Full Story / Annotate"}">${isUser ? "Edit" : "Story / Edit"}</button>`;
      const closeBtn = isOpen
        ? t.can_sell_now === false && role === "AGENT"
          ? `<button class="ctrl-btn" disabled title="Next-Day Holding Rule unlocks ${t.earliest_exit_date}" style="padding:4px 7px;font-size:10.5px;opacity:0.65;">Next-Day</button>`
          : `<button class="ctrl-btn j-close-btn" data-jid="${t.id}" style="padding:4px 8px;font-size:11px;">Close</button>`
        : "";
      const delBtn = isUser || isSuggested
        ? `<button class="ctrl-btn j-del-btn" data-jid="${t.id}" style="padding:4px 7px;font-size:11px;color:#fda4af;" title="Remove">✕</button>`
        : "";

      return `
        <tr>
          <td>${cohortBadge}</td>
          <td>
            <strong style="color:#fff;font-size:13px;">${escHtml(t.ticker)}</strong>
            <div class="muted" style="font-size:10.5px;max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${escHtml(t.company_name || t.ticker)}</div>
          </td>
          <td>${sideBadgeHtml(side)}</td>
          <td><span class="badge ${t5kStrategyBadgeClass(t.strategy_name)}">${escHtml(t.strategy_name)}</span>${setupSub}</td>
          <td>${stBadge}</td>
          <td>${renderPriceJourneyVisual(t, livePx)}</td>
          <td class="num ${pnl >= 0 ? "text-emerald" : "text-rose"}">
            <strong style="font-size:13px;">${pnl >= 0 ? "+" : "-"}$${Math.abs(pnl).toFixed(2)}</strong>
            <div style="font-size:10.5px;">${rHuman}</div>
          </td>
          <td><div style="display:flex;gap:4px;align-items:center;flex-wrap:wrap;">${gradeBadgeHtml(t.execution_grade)}${psyBadgeHtml(t.emotion_tag)}</div></td>
          <td class="why-taken-cell" title="${escHtml(whyTxt)}"><div class="why-taken-clamp">${escHtml(whyTxt)}</div>${lessonSub}</td>
          <td>
            <div style="display:flex;gap:4px;align-items:center;">
              ${editBtn}
              ${closeBtn}
              ${delBtn}
            </div>
          </td>
        </tr>`;
    })
    .join("");

  tbody.querySelectorAll(".j-edit-btn").forEach((b) => {
    b.addEventListener("click", () => {
      const id = Number(b.dataset.jid);
      const trade = (state.journalData?.trades || []).find((x) => Number(x.id) === id);
      if (trade) openJointEditModal(trade);
    });
  });

  tbody.querySelectorAll(".j-close-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      const id = b.dataset.jid;
      b.disabled = true;
      b.textContent = "Closing...";
      try {
        const res = await apiFetch(`/api/test5k/trades/${id}/close`, { method: "POST" });
        state.journalData = res.journal;
        state.test5kData = res.dashboard;
        renderJointJournal(res.journal);
        showToast(`Closed joint journal trade #${id} at live market price.`);
      } catch (err) {
        showToast(`Close blocked: ${err.message}`);
        b.disabled = false;
        b.textContent = "Close";
      }
    });
  });

  tbody.querySelectorAll(".j-del-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      const id = b.dataset.jid;
      try {
        const res = await apiFetch(`/api/joint-journal/trades/${id}`, { method: "DELETE" });
        state.journalData = res.journal;
        renderJointJournal(res.journal);
        showToast("Removed trade from Joint Journal.");
      } catch (err) {
        showToast(`Delete failed: ${err.message}`);
      }
    });
  });
}

function sideBadgeHtml(side) {
  const s = (side || "LONG").toUpperCase();
  return `<span class="badge ${s === "SHORT" ? "badge-side-short" : "badge-side-long"}">${s}</span>`;
}

function updateJointEditPreview() {
  const entry = parseFloat(document.getElementById("jEditEntry").value) || 0;
  const sl = parseFloat(document.getElementById("jEditSl").value) || 0;
  const tp = parseFloat(document.getElementById("jEditTp").value) || 0;
  const shares = parseFloat(document.getElementById("jEditShares").value) || 0;
  const fees = Math.max(0, parseFloat(document.getElementById("jEditFees").value) || 0);
  const side = document.getElementById("jEditSide").value || "LONG";
  const status = document.getElementById("jEditStatus").value || "OPEN";
  const exitPx = parseFloat(document.getElementById("jEditExit").value) || 0;

  const box = document.getElementById("jEditPreview");
  const riskPs = side === "SHORT" ? sl - entry : entry - sl;
  const rewardPs = side === "SHORT" ? entry - tp : tp - entry;
  const rr = riskPs > 0 && rewardPs > 0 ? (rewardPs / riskPs).toFixed(2) : "—";
  const cap = (entry * shares).toFixed(2);
  let pnlTxt = "Open (tracking live)";
  let pnlCls = "muted";
  if (status !== "OPEN" && exitPx > 0 && shares > 0) {
    const gross = side === "SHORT" ? (entry - exitPx) * shares : (exitPx - entry) * shares;
    const net = gross - fees;
    const rMult = riskPs > 0 ? ((side === "SHORT" ? entry - exitPx : exitPx - entry) / riskPs).toFixed(2) : "0.00";
    pnlTxt = `${net >= 0 ? "+" : "-"}$${Math.abs(net).toFixed(2)} (${Number(rMult) >= 0 ? "+" : ""}${rMult}R)`;
    pnlCls = net >= 0 ? "text-emerald" : "text-rose";
  }
  box.innerHTML = `
    <span>Capital: <strong>$${cap}</strong> · Risk 1R: <strong>$${Math.max(0, riskPs * shares).toFixed(2)}</strong></span>
    <span>Planned R:R: <strong>${rr}:1</strong> · Fees: <strong>$${fees.toFixed(2)}</strong></span>
    <span class="${pnlCls}">Projected Net P&amp;L: <strong>${pnlTxt}</strong></span>`;
}

function openJointEditModal(trade) {
  const isAgent = (trade.trader_role || "AGENT").toUpperCase() !== "USER";
  document.getElementById("jEditId").value = trade.id;
  document.getElementById("jEditRole").value = trade.trader_role || "AGENT";
  document.getElementById("jEditTitle").textContent = `${isAgent ? "Review Agent" : "Edit Personal"} Trade #${trade.id} · ${trade.ticker}`;
  document.getElementById("jEditSub").textContent = isAgent
    ? "Annotate Setup Tag, Execution Grade, Psychology & Lessons on this Test 5K Agent trade"
    : "Modify any execution parameter, R:R level, fees, status, grade, psychology or review notes";
  document.getElementById("jEditAgentNotice").classList.toggle("hidden", !isAgent);

  document.getElementById("jEditSym").value = trade.ticker || "";
  document.getElementById("jEditSide").value = (trade.side || "LONG").toUpperCase();
  const stratEl = document.getElementById("jEditStrategy");
  const sVal = trade.strategy_name || "Custom Strategy";
  if (!Array.from(stratEl.options).some((o) => o.value === sVal)) {
    const opt = document.createElement("option");
    opt.value = sVal;
    opt.textContent = sVal;
    stratEl.appendChild(opt);
  }
  stratEl.value = sVal;
  document.getElementById("jEditStatus").value = trade.status || "OPEN";
  document.getElementById("jEditEntry").value = Number(trade.entry_price || 0).toFixed(2);
  document.getElementById("jEditSl").value = Number(trade.stop_loss || 0).toFixed(2);
  document.getElementById("jEditTp").value = Number(trade.take_profit || 0).toFixed(2);
  document.getElementById("jEditExit").value = trade.exit_price ? Number(trade.exit_price).toFixed(2) : "";
  document.getElementById("jEditShares").value = Number(trade.shares || 1);
  document.getElementById("jEditFees").value = Number(trade.fees || 0).toFixed(2);
  document.getElementById("jEditSetup").value = trade.setup_tag || "";
  document.getElementById("jEditGrade").value = trade.execution_grade || "";
  document.getElementById("jEditEmotion").value = trade.emotion_tag || "";
  document.getElementById("jEditOpenedAt").value = trade.opened_at || "";
  document.getElementById("jEditWhyTaken").value = trade.why_taken || "";
  document.getElementById("jEditNotes").value = trade.notes || "";
  document.getElementById("jEditLessons").value = trade.lessons || "";

  const lockedIds = ["jEditSym", "jEditSide", "jEditStrategy", "jEditStatus", "jEditEntry", "jEditSl", "jEditTp", "jEditExit", "jEditShares", "jEditFees", "jEditOpenedAt", "btnJointEditRecalcTp"];
  lockedIds.forEach((elId) => {
    const el = document.getElementById(elId);
    if (el) el.disabled = isAgent;
  });

  updateJointEditPreview();
  document.getElementById("jointEditModalBackdrop").classList.remove("hidden");
}

function closeJointEditModal() {
  document.getElementById("jointEditModalBackdrop").classList.add("hidden");
}

document.getElementById("btnCloseJointEdit").addEventListener("click", closeJointEditModal);
document.getElementById("btnCancelJointEdit").addEventListener("click", closeJointEditModal);
document.getElementById("jointEditModalBackdrop").addEventListener("click", (e) => {
  if (e.target.id === "jointEditModalBackdrop") closeJointEditModal();
});
["jEditEntry", "jEditSl", "jEditTp", "jEditShares", "jEditFees", "jEditSide", "jEditStatus", "jEditExit"].forEach((id) => {
  document.getElementById(id).addEventListener("input", updateJointEditPreview);
  document.getElementById(id).addEventListener("change", updateJointEditPreview);
});
document.getElementById("btnJointEditRecalcTp").addEventListener("click", () => {
  const e = parseFloat(document.getElementById("jEditEntry").value);
  const s = parseFloat(document.getElementById("jEditSl").value);
  const side = document.getElementById("jEditSide").value || "LONG";
  const tp = calc3to1Tp(e, s, side);
  if (tp !== null) {
    document.getElementById("jEditTp").value = tp.toFixed(2);
    updateJointEditPreview();
  } else {
    showToast(side === "SHORT" ? "For SHORT, Stop Loss must be above Entry." : "For LONG, Stop Loss must be below Entry.");
  }
});

document.getElementById("jointEditForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = Number(document.getElementById("jEditId").value);
  const isAgent = (document.getElementById("jEditRole").value || "AGENT").toUpperCase() !== "USER";
  const btn = document.getElementById("btnSaveJointEdit");
  btn.disabled = true;
  btn.textContent = "Saving...";

  const payload = {
    setup_tag: document.getElementById("jEditSetup").value.trim(),
    execution_grade: document.getElementById("jEditGrade").value.trim(),
    emotion_tag: document.getElementById("jEditEmotion").value.trim(),
    why_taken: document.getElementById("jEditWhyTaken").value.trim(),
    notes: document.getElementById("jEditNotes").value.trim(),
    lessons: document.getElementById("jEditLessons").value.trim(),
  };
  if (!isAgent) {
    const status = document.getElementById("jEditStatus").value;
    const exVal = parseFloat(document.getElementById("jEditExit").value);
    Object.assign(payload, {
      ticker: document.getElementById("jEditSym").value.trim().toUpperCase(),
      side: document.getElementById("jEditSide").value,
      strategy_name: document.getElementById("jEditStrategy").value,
      status,
      entry_price: parseFloat(document.getElementById("jEditEntry").value),
      stop_loss: parseFloat(document.getElementById("jEditSl").value),
      take_profit: parseFloat(document.getElementById("jEditTp").value),
      shares: parseFloat(document.getElementById("jEditShares").value),
      fees: Math.max(0, parseFloat(document.getElementById("jEditFees").value) || 0),
      exit_price: status !== "OPEN" && Number.isFinite(exVal) ? exVal : null,
      opened_at: document.getElementById("jEditOpenedAt").value.trim() || undefined,
    });
  }

  try {
    const res = await apiFetch(`/api/joint-journal/trades/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    state.journalData = res.journal;
    if (res.dashboard) state.test5kData = res.dashboard;
    renderJointJournal(res.journal);
    closeJointEditModal();
    showToast(`Saved updates to trade #${id}.`);
  } catch (err) {
    showToast(`Update failed: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Save Trade Changes";
  }
});

async function loadJointJournal(syncFirst = false) {
  try {
    const data = await apiFetch(syncFirst ? "/api/joint-journal/sync" : "/api/joint-journal", {
      method: syncFirst ? "POST" : "GET",
    });
    state.journalData = data;
    renderJointJournal(data);
    if ((data?.suggested?.trades_count || 0) === 0 && !syncFirst) {
      apiFetch("/api/recommendations/long-suggest")
        .then((res) => {
          if (res?.macro_env && !data.macro_env) renderMacroPulseBanner("journalMacroBanner", res.macro_env);
          if ((res?.newly_logged_to_journal || 0) > 0) loadJointJournal(false);
        })
        .catch(() => {});
    }
  } catch (err) {
    showToast(`Joint Journal load failed: ${err.message}`);
  }
}

function autoCalcJournal3to1Tp() {
  const e = parseFloat(document.getElementById("jAddEntry").value);
  const s = parseFloat(document.getElementById("jAddSl").value);
  const side = document.getElementById("jAddSide").value || "LONG";
  const tp = calc3to1Tp(e, s, side);
  if (tp !== null) {
    document.getElementById("jAddTp").value = tp.toFixed(2);
  }
}
document.getElementById("jAddEntry").addEventListener("input", autoCalcJournal3to1Tp);
document.getElementById("jAddSl").addEventListener("input", autoCalcJournal3to1Tp);
document.getElementById("jAddSide").addEventListener("change", autoCalcJournal3to1Tp);
document.getElementById("jAddStatus").addEventListener("change", (e) => {
  const isClosed = e.target.value === "CLOSED";
  const exInp = document.getElementById("jAddExit");
  exInp.disabled = !isClosed;
  document.getElementById("jAddExitWrap").style.opacity = isClosed ? "1" : "0.55";
});

document.getElementById("btnJournalAutoFill").addEventListener("click", async () => {
  const sym = (document.getElementById("jAddSym").value || "AAPL").trim().toUpperCase();
  const btn = document.getElementById("btnJournalAutoFill");
  btn.disabled = true;
  btn.textContent = "Loading Live 3:1...";
  try {
    const res = await apiFetch(`/api/recommendations/analyze?symbol=${encodeURIComponent(sym)}&entry_mode=market`);
    const p = res.market_plan || res.trade_plan;
    document.getElementById("jAddSide").value = "LONG";
    document.getElementById("jAddEntry").value = p.entry.toFixed(2);
    document.getElementById("jAddSl").value = p.stop_loss.toFixed(2);
    document.getElementById("jAddTp").value = p.take_profit.toFixed(2);
    showToast(`Auto-filled ${sym} live 3:1 levels (Entry $${p.entry.toFixed(2)}, SL $${p.stop_loss.toFixed(2)}, TP $${p.take_profit.toFixed(2)}).`);
  } catch (err) {
    showToast(`Could not auto-fill ${sym}: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Auto-Fill Live 3:1 Levels";
  }
});

document.getElementById("btnJournalAddTrade").addEventListener("click", async () => {
  const sym = (document.getElementById("jAddSym").value || "").trim().toUpperCase();
  const side = document.getElementById("jAddSide").value || "LONG";
  const strat = document.getElementById("jAddStrategy").value;
  const setupTag = document.getElementById("jAddSetup").value;
  const grade = document.getElementById("jAddGrade").value;
  const emotion = document.getElementById("jAddEmotion").value;
  const status = document.getElementById("jAddStatus").value;
  const entry = parseFloat(document.getElementById("jAddEntry").value);
  const sl = parseFloat(document.getElementById("jAddSl").value);
  const tpVal = parseFloat(document.getElementById("jAddTp").value);
  const shares = parseFloat(document.getElementById("jAddShares").value) || 1;
  const fees = Math.max(0, parseFloat(document.getElementById("jAddFees").value) || 0);
  const exVal = parseFloat(document.getElementById("jAddExit").value);
  const notes = document.getElementById("jAddNotes").value;
  const lessons = document.getElementById("jAddLessons").value;

  const validLevels = side === "SHORT" ? entry > 0 && sl > entry : entry > 0 && sl > 0 && sl < entry;
  if (!sym || !validLevels) {
    showToast(side === "SHORT" ? "For SHORT, provide Entry > $0 and Stop Loss > Entry." : "For LONG, provide Entry > $0 and Stop Loss < Entry.");
    return;
  }
  const tpValid = side === "SHORT" ? Number.isFinite(tpVal) && tpVal > 0 && tpVal < entry : Number.isFinite(tpVal) && tpVal > entry;
  const btn = document.getElementById("btnJournalAddTrade");
  btn.disabled = true;
  btn.textContent = "Saving...";
  try {
    const res = await apiFetch("/api/joint-journal/trades", {
      method: "POST",
      body: JSON.stringify({
        symbol: sym,
        side,
        strategy_name: strat,
        setup_tag: setupTag || null,
        execution_grade: grade || null,
        emotion_tag: emotion || null,
        entry_price: entry,
        stop_loss: sl,
        take_profit: tpValid ? tpVal : null,
        shares,
        fees,
        status,
        exit_price: status === "CLOSED" && Number.isFinite(exVal) ? exVal : null,
        notes,
        lessons,
      }),
    });
    state.journalData = res.journal;
    renderJointJournal(res.journal);
    document.getElementById("jAddNotes").value = "";
    document.getElementById("jAddLessons").value = "";
    showToast(`Added ${side} ${sym} (${strat}) to Joint Journal!`);
  } catch (err) {
    showToast(`Could not add trade: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "+ Add Trade to Journal";
  }
});

document.getElementById("btnJournalSync").addEventListener("click", async () => {
  const btn = document.getElementById("btnJournalSync");
  btn.disabled = true;
  btn.textContent = "Syncing...";
  await loadJointJournal(true);
  btn.disabled = false;
  btn.textContent = "Sync Live Market";
});

document.getElementById("btnJournalSuggestLong").addEventListener("click", async () => {
  const btn = document.getElementById("btnJournalSuggestLong");
  btn.disabled = true;
  btn.textContent = "Scanning Macro Longs...";
  try {
    const res = await apiFetch("/api/joint-journal/suggest-long", { method: "POST" });
    if (res.journal) {
      state.journalData = res.journal;
      renderJointJournal(res.journal);
    }
    if (res.warming) {
      showToast("Suggesting Agent is scanning S&P 500, Economic News & all strategies for Long picks...");
      for (let i = 0; i < 24; i++) {
        await new Promise((r) => setTimeout(r, 2500));
        const poll = await apiFetch("/api/recommendations/long-suggest");
        if (!poll.warming) break;
      }
      await loadJointJournal(false);
    }
    showToast("Macro Long Picks updated in Journal Diagram 3!");
  } catch (err) {
    showToast(`Macro Long scan note: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Suggest Macro Longs";
  }
});

bindPillGroup("journalMetricPills", "jmetric", "journalMetric", () => {
  if (state.journalData) renderJointJournal(state.journalData);
});
bindPillGroup("journalRolePills", "jrole", "journalRole", () => {
  if (state.journalData) renderJointJournal(state.journalData);
});
document.getElementById("journalFilterStatus").addEventListener("change", (e) => {
  state.journalStatus = e.target.value;
  if (state.journalData) renderJointJournal(state.journalData);
});

// Boot
(async function init() {
  refreshHealthBadge();
  loadAgentStatus();
  for (let attempt = 0; attempt < 75; attempt++) {
    try {
      const cached = await apiFetch("/api/scan/cached");
      if (cached.agent) renderAgentTab(cached.agent);
      if (cached.stocks && cached.stocks.length > 0) {
        state.stocks = cached.stocks;
        state.summary = cached.summary || {};
        state.settings = cached.settings || {};
        renderAllDashViews();
        refreshHealthBadge();
        return;
      }
      const agState = cached.agent?.state;
      if (agState === "INITIALIZING" || agState === "SCANNING" || agState === "UPDATING_OUTCOMES") {
        document.getElementById("scanStatusText").textContent = "Agent warming 3-source scan...";
        await new Promise((r) => setTimeout(r, 2000));
        continue;
      }
      break;
    } catch (_) {
      document.getElementById("scanStatusText").textContent = "Waking cloud server...";
      await new Promise((r) => setTimeout(r, 2500));
    }
  }
  await runScan(false);
})();

// =========================================================================
// 2-YEAR RESEARCH, NEW STRATEGIES & PRE-EARNINGS FINANCIAL SCORECARD TAB
// =========================================================================
function renderResearchTab(data) {
  if (!data) return;
  const metaEl = document.getElementById("researchWindowMeta");
  if (metaEl && data.study_window) metaEl.textContent = data.study_window;

  const insGrid = document.getElementById("researchInsightsGrid");
  if (insGrid) {
    insGrid.innerHTML = (data.key_findings || [])
      .map(
        (f) => `
        <div class="card journal-pro-card" style="padding:16px 18px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
            <h4 style="font-size:14px;color:#fff;margin:0;">${escHtml(f.title)}</h4>
          </div>
          <p style="font-size:12.5px;line-height:1.55;color:#cbd5e1;margin:0;">${escHtml(f.insight)}</p>
          <div class="why-taken-inline" style="margin-top:4px;"><strong>Takeaway:</strong> ${escHtml(f.verdict)}</div>
        </div>`
      )
      .join("");
  }

  const btBody = document.getElementById("researchBacktestBody");
  if (btBody) {
    btBody.innerHTML = (data.backtest_table || [])
      .map((r) => {
        const stCls =
          r.status.includes("Best") || r.status.includes("Proven")
            ? "badge-pass"
            : r.status === "Rejected"
            ? "badge-fail"
            : "badge-tbd";
        return `
          <tr>
            <td><strong style="color:#fff;">${escHtml(r.strategy)}</strong></td>
            <td class="num">${r.samples}</td>
            <td class="num"><strong>${escHtml(r.win_rate)}</strong></td>
            <td class="num">${escHtml(r.avg_return)}</td>
            <td class="num">${escHtml(r.rocket_20_rate)}</td>
            <td class="num"><strong>${escHtml(r.profit_factor)}</strong></td>
            <td><span class="badge ${stCls}">${escHtml(r.status)}</span></td>
          </tr>`;
      })
      .join("");
  }

  const upBody = document.getElementById("researchUpcomingFinBody");
  if (upBody) {
    const upRows = data.upcoming_financial_scorecard || [];
    upBody.innerHTML = !upRows.length
      ? `<tr><td colspan="9" class="empty-state">Run or wait for the live earnings scan to populate upcoming financial statements.</td></tr>`
      : upRows
          .map((u) => {
            const igCls = u.ignition_status === "IGNITION" ? "badge-pass" : u.ignition_status === "WATCH" ? "badge-watch" : "badge-tbd";
            const beatCls = (u.beat_rate_pct || 0) >= 75 ? "text-emerald" : (u.beat_rate_pct || 0) < 50 ? "text-rose" : "";
            return `
              <tr data-rticker="${escHtml(u.ticker)}" data-rdate="${escHtml(u.earnings_date || '')}" data-rtiming="${escHtml(u.timing || 'TBD')}" style="cursor:pointer;">
                <td><strong>${escHtml(u.ticker)}</strong><div class="muted" style="font-size:10.5px;">${escHtml(u.company_name || "")}</div></td>
                <td class="mono" style="font-size:11.5px;">${escHtml(u.earnings_date || "—")} <span class="muted">${escHtml(u.timing || "")}</span></td>
                <td class="num"><strong>${u.fin_score ?? "—"}</strong>/100</td>
                <td class="num ${pctClass(u.revenue_growth)}">${fmtPct(u.revenue_growth)}</td>
                <td class="num">${u.operating_margin != null ? `${u.operating_margin}%` : "—"}</td>
                <td class="num ${beatCls}"><strong>${u.beat_rate_pct != null ? `${u.beat_rate_pct}%` : "—"}</strong></td>
                <td class="num">${u.vol_2d_vs_prior3d != null ? `${u.vol_2d_vs_prior3d}x ${u.up_vol_surge ? "▲" : ""}` : "—"}</td>
                <td><span class="badge ${igCls}">${escHtml(u.ignition_status)}</span></td>
                <td class="why-taken-cell">${escHtml(u.fin_opinion || u.beat_outlook)}</td>
              </tr>`;
          })
          .join("");
    upBody.querySelectorAll("tr[data-rticker]").forEach((tr) => {
      tr.addEventListener("click", () => openStockDrawer(tr.dataset.rticker, tr.dataset.rdate, tr.dataset.rtiming));
    });
  }

  const mfBody = document.getElementById("researchMissedFlyersBody");
  if (mfBody) {
    mfBody.innerHTML = (data.missed_flyers_case_study || [])
      .map(
        (m) => `
        <tr>
          <td><strong style="color:#fff;">${escHtml(m.ticker)}</strong></td>
          <td class="num ${m.move_1d.startsWith("-") ? "text-rose" : "text-emerald"}"><strong>${escHtml(m.move_1d)}</strong></td>
          <td class="num ${m.max_5d.startsWith("-") ? "text-rose" : "text-emerald"}"><strong>${escHtml(m.max_5d)}</strong></td>
          <td class="num">${escHtml(m.vol_2d_3d)}</td>
          <td class="num">${escHtml(m.eps_surp)}</td>
          <td class="num"><strong>${m.fin_score}/100</strong></td>
          <td><span class="badge badge-tbd">${escHtml(m.why_missed)}</span></td>
          <td class="why-taken-cell">${escHtml(m.cause_summary)}</td>
        </tr>`
      )
      .join("");
  }
}

async function loadResearchSummary() {
  try {
    const res = await apiFetch("/api/research/summary");
    state.researchData = res;
    state.researchLoadedOnce = true;
    renderResearchTab(res);
  } catch (err) {
    showToast(`Research summary note: ${err.message}`);
  }
}

document.getElementById("btnRefreshResearch")?.addEventListener("click", () => loadResearchSummary());

document.getElementById("btnRunCustomBacktest")?.addEventListener("click", async () => {
  const btn = document.getElementById("btnRunCustomBacktest");
  btn.disabled = true;
  btn.textContent = "Running Backtest...";
  try {
    const symsRaw = (document.getElementById("btSymbols")?.value || "").trim();
    const symbols = symsRaw ? symsRaw.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean) : null;
    const res = await apiFetch("/api/research/backtest", {
      method: "POST",
      body: JSON.stringify({
        symbols,
        rsi_min: Number(document.getElementById("btRsiMin")?.value || 40),
        rsi_max: Number(document.getElementById("btRsiMax")?.value || 68),
        vol_surge_min: Number(document.getElementById("btVolMin")?.value || 1.25),
        stop_atr_mult: Number(document.getElementById("btAtrMult")?.value || 2.0),
        rr_target: Number(document.getElementById("btRrTarget")?.value || 3.0),
      }),
    });
    const box = document.getElementById("btResultsBox");
    if (box) box.style.display = "block";
    const s = res.summary || {};
    document.getElementById("btSummaryCards").innerHTML = `
      <div class="kpi-box"><div class="kpi-top"><span>2-Yr Net Return</span></div><div class="kpi-mid"><span class="kpi-num ${s.total_return_pct >= 0 ? "text-emerald" : "text-rose"}">${s.total_return_pct >= 0 ? "+" : ""}${s.total_return_pct}%</span><span class="delta-pill ${s.net_pnl_usd >= 0 ? "pos" : "neg"}">$${s.net_pnl_usd}</span></div><div class="kpi-sub">${s.trades_count} simulated trades (${s.symbols_tested} stocks)</div></div>
      <div class="kpi-box"><div class="kpi-top"><span>Win Rate &amp; PF</span></div><div class="kpi-mid"><span class="kpi-num">${s.win_rate_pct}%</span><span class="delta-pill blue">PF ${s.profit_factor}</span></div><div class="kpi-sub">${s.wins} wins / ${s.losses} losses</div></div>
      <div class="kpi-box"><div class="kpi-top"><span>Avg Trade Return</span></div><div class="kpi-mid"><span class="kpi-num ${s.avg_return_pct >= 0 ? "text-emerald" : "text-rose"}">${s.avg_return_pct >= 0 ? "+" : ""}${s.avg_return_pct}%</span><span class="delta-pill">${s.avg_r_multiple}R avg</span></div><div class="kpi-sub">$100 risk per trade</div></div>
      <div class="kpi-box"><div class="kpi-top"><span>Max Drawdown</span></div><div class="kpi-mid"><span class="kpi-num text-rose">-${s.max_drawdown_pct}%</span></div><div class="kpi-sub">End Eq: $${Number(s.ending_equity || 10000).toLocaleString()}</div></div>
    `;
    const eqPts = (res.equity_curve || []).map((p) => Number(p.equity || 10000));
    document.getElementById("btEquityChart").innerHTML = typeof t5kBuildSplineSvg === "function"
      ? t5kBuildSplineSvg(eqPts, s.total_return_pct >= 0 ? "#30d158" : "#ff453a", s.total_return_pct >= 0 ? "rgba(48,209,88,0.14)" : "rgba(255,69,58,0.14)", "#0a84ff", `$${Math.round(s.ending_equity || 10000).toLocaleString()}`)
      : "";
    document.getElementById("btTradesBody").innerHTML = (res.trades || []).slice(0, 40)
      .map((t) => `
        <tr>
          <td><strong style="color:#fff;">${escHtml(t.ticker)}</strong></td>
          <td class="mono">${t.entry_date}</td>
          <td class="mono">${t.exit_date}</td>
          <td class="num">$${t.entry_price}</td>
          <td class="num">$${t.exit_price}</td>
          <td class="num">${t.vol_surge}x</td>
          <td><span class="badge ${t.outcome === "TP_HIT" ? "badge-pass" : t.outcome === "SL_HIT" ? "badge-fail" : "badge-tbd"}">${escHtml(t.outcome)}</span></td>
          <td class="num ${t.return_pct >= 0 ? "text-emerald" : "text-rose"}">${t.return_pct >= 0 ? "+" : ""}${t.return_pct}%</td>
          <td class="num ${t.pnl_usd >= 0 ? "text-emerald" : "text-rose"}"><strong>${t.pnl_usd >= 0 ? "+" : "-"}$${Math.abs(t.pnl_usd).toFixed(2)}</strong></td>
        </tr>`)
      .join("");
    showToast(`2-Yr Backtest complete: ${s.trades_count} trades, PF ${s.profit_factor}`);
  } catch (err) {
    showToast(`Backtest error: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "▶ Run 2-Yr Backtest";
  }
});
