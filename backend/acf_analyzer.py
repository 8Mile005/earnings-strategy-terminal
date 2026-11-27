import math
import random
import statistics


def _safe_div(a, b, default=0.0):
    return (a / b) if b and abs(b) > 1e-9 else default


def _cagr(start_val, end_val, n):
    if n <= 0 or start_val <= 0 or end_val <= 0:
        return None
    return (end_val / start_val) ** (1.0 / n) - 1.0


def _compute_regression_beta(stock_series, bench_series):
    """Align monthly price timestamps and compute OLS beta, R^2, and annualized stock vol."""
    if len(stock_series) < 12 or len(bench_series) < 12:
        return 1.0, 0.25, 0.30, 0.16
    # Bucket by YYYY-MM
    import time
    def to_ym_map(series):
        m = {}
        for ts, p in series:
            tm = time.gmtime(ts)
            m[f"{tm.tm_year}-{tm.tm_mon:02d}"] = p
        return m

    sm = to_ym_map(stock_series)
    bm = to_ym_map(bench_series)
    common = sorted(set(sm) & set(bm))
    if len(common) < 12:
        return 1.0, 0.25, 0.30, 0.16
    rs, rb = [], []
    for i in range(1, len(common)):
        s0, s1 = sm[common[i - 1]], sm[common[i]]
        b0, b1 = bm[common[i - 1]], bm[common[i]]
        if s0 > 0 and b0 > 0:
            rs.append(s1 / s0 - 1.0)
            rb.append(b1 / b0 - 1.0)
    if len(rs) < 10:
        return 1.0, 0.25, 0.30, 0.16
    ms = statistics.mean(rs)
    mb = statistics.mean(rb)
    cov = sum((x - ms) * (y - mb) for x, y in zip(rs, rb)) / (len(rs) - 1)
    var_b = sum((y - mb) ** 2 for y in rb) / (len(rb) - 1)
    var_s = sum((x - ms) ** 2 for x in rs) / (len(rs) - 1)
    beta = _safe_div(cov, var_b, 1.0)
    corr = _safe_div(cov, math.sqrt(max(var_s * var_b, 1e-12)), 0.5)
    r2 = corr ** 2
    vol_s = math.sqrt(max(var_s, 0.0)) * math.sqrt(12.0)
    vol_b = math.sqrt(max(var_b, 0.0)) * math.sqrt(12.0)
    return beta, r2, vol_s, vol_b


def _compute_technicals(daily_series, live_price, high52, low52):
    closes = [p for _, p in daily_series] if daily_series else []
    if not closes:
        return {
            "price": live_price,
            "sma50": live_price,
            "sma200": live_price,
            "rsi14": 50.0,
            "drawdown_52w": 0.0,
            "ret_3m": 0.0,
            "trend_state": "Neutral (No Daily Feed)",
            "trend_score": 8.0,
        }
    p = live_price or closes[-1]
    sma50 = statistics.mean(closes[-50:]) if len(closes) >= 50 else statistics.mean(closes)
    sma200 = statistics.mean(closes[-200:]) if len(closes) >= 200 else statistics.mean(closes)
    hi = max(high52 or 0.0, max(closes))
    lo = min(low52 or 1e9, min(closes))
    dd = _safe_div(p - hi, hi, 0.0)
    ret_3m = _safe_div(p - closes[-63], closes[-63], 0.0) if len(closes) > 63 else _safe_div(p - closes[0], closes[0], 0.0)

    # 14-day RSI
    gains, losses = [], []
    window = closes[-15:] if len(closes) >= 15 else closes
    for i in range(1, len(window)):
        chg = window[i] - window[i - 1]
        gains.append(max(0.0, chg))
        losses.append(max(0.0, -chg))
    avg_g = statistics.mean(gains) if gains else 0.0
    avg_l = statistics.mean(losses) if losses else 0.0
    if avg_l < 1e-9:
        rsi = 70.0 if avg_g > 0 else 50.0
    else:
        rs = avg_g / avg_l
        rsi = 100.0 - (100.0 / (1.0 + rs))

    above_50 = p > sma50
    above_200 = p > sma200
    golden = sma50 > sma200
    if above_50 and above_200 and golden and rsi < 72:
        t_state = "Confirmed Long Uptrend"
        t_score = 14.0
    elif above_200 and not above_50 and dd <= -0.10 and rsi < 48:
        t_state = "Pullback in Primary Uptrend (Accumulation Zone)"
        t_score = 11.5
    elif above_50 and not above_200:
        t_state = "Early Recovery (Above 50-DMA, Below 200-DMA)"
        t_score = 9.0
    elif not above_50 and not above_200:
        t_state = "Downtrend / Base Building (Wait for Reclaim of 50-DMA)"
        t_score = 4.0
    else:
        t_state = "Sideways / Overbought Consolidation"
        t_score = 8.0

    return {
        "price": round(p, 2),
        "sma50": round(sma50, 2),
        "sma200": round(sma200, 2),
        "high52w": round(hi, 2),
        "low52w": round(lo, 2),
        "rsi14": round(rsi, 1),
        "drawdown_52w": round(dd, 4),
        "ret_3m": round(ret_3m, 4),
        "trend_state": t_state,
        "trend_score": t_score,
    }


def _norm_inv(u, mean, sd):
    """Inverse normal via Box-Muller using two uniforms or Acklam's approximation."""
    # Acklam rational approximation for standard normal inverse CDF
    u = max(1e-7, min(1.0 - 1e-7, u))
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    plow = 0.02425
    phigh = 1 - plow
    if u < plow:
        q = math.sqrt(-2 * math.log(u))
        z = (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    elif u <= phigh:
        q = u - 0.5
        r = q * q
        z = (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)
    else:
        q = math.sqrt(-2 * math.log(1 - u))
        z = -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    return mean + sd * z


def analyze_company(ds, market_ctx, peer_analysis=None, erp=0.05):
    yrs = ds["years"]
    n_yrs = len(yrs)
    # Use last 5 years (or available) for multi-year windows
    w_start = max(0, n_yrs - 6)
    n_cagr = max(1, n_yrs - 1 - w_start)

    live_price = ds.get("live_price") or ds["year_end_prices"][-1]
    shares = max(ds["shares"][-1], 1e-6)
    mkt_cap = live_price * shares

    # --- 1. LO1: Capital Allocation & Shareholder Return ---
    rev = ds["revenue"]
    capex = [-x for x in ds["capex_neg"]]
    ocf = ds["ocf"]
    fcf = ds["fcf"]
    acq = [-x for x in ds["acq_neg"]]
    div_paid = [-x for x in ds["div_paid_neg"]]
    buybacks = [-x for x in ds["buybacks_neg"]]
    ta = ds["total_assets"]

    capex_rev_5y = statistics.mean([_safe_div(c, r) for c, r in zip(capex[-5:], rev[-5:])])
    acq_assets_5y = statistics.mean([_safe_div(a, t) for a, t in zip(acq[-5:], ta[-5:])])
    capex_ocf_5y = statistics.mean([_safe_div(c, o) for c, o in zip(capex[-5:], ocf[-5:]) if o > 0] or [0.0])
    total_payout_5y = sum(div_paid[-5:]) + sum(buybacks[-5:])
    total_fcf_5y = sum(fcf[-5:])
    payout_fcf_5y = _safe_div(total_payout_5y, total_fcf_5y, 0.0) if total_fcf_5y > 0 else 1.5

    rev_cagr = _cagr(rev[w_start], rev[-1], n_cagr) or 0.0
    eps_cagr = _cagr(ds["eps"][w_start], ds["eps"][-1], n_cagr)
    px_cagr = _cagr(ds["year_end_prices"][w_start], ds["year_end_prices"][-1], n_cagr) or 0.0
    dps_vals = ds["dps"]
    dps_cagr = _cagr(dps_vals[w_start], dps_vals[-1], n_cagr) if dps_vals[w_start] > 0 and dps_vals[-1] > 0 else None

    # 5-yr TSR
    p_start = ds["year_end_prices"][w_start]
    p_end = ds["year_end_prices"][-1]
    div_sum = sum(dps_vals[w_start + 1:])
    tsr_total = _safe_div(p_end - p_start + div_sum, p_start, 0.0)
    tsr_cagr = ((1.0 + tsr_total) ** (1.0 / n_cagr) - 1.0) if (1.0 + tsr_total) > 0 else -0.15

    # --- 2. LO2: Working Capital & Recession Stress Test ---
    ar = ds["ar"]
    inv = ds["inventory"]
    ap = ds["ap"]
    cogs = ds["cogs"]
    ca = ds["current_assets"]
    cl = ds["current_liab"]

    dio_list, dso_list, dpo_list, ccc_list, cr_list, qr_list, nwc_list = [], [], [], [], [], [], []
    for i in range(1, n_yrs):
        avg_inv = 0.5 * (inv[i - 1] + inv[i])
        avg_ar = 0.5 * (ar[i - 1] + ar[i])
        avg_ap = 0.5 * (ap[i - 1] + ap[i])
        dio = _safe_div(avg_inv, cogs[i]) * 365.0 if cogs[i] > 0 else 0.0
        dso = _safe_div(avg_ar, rev[i]) * 365.0 if rev[i] > 0 else 0.0
        dpo = _safe_div(avg_ap, cogs[i]) * 365.0 if cogs[i] > 0 else 0.0
        dio_list.append(dio)
        dso_list.append(dso)
        dpo_list.append(dpo)
        ccc_list.append(dio + dso - dpo)
        cr_list.append(_safe_div(ca[i], cl[i]))
        qr_list.append(_safe_div(ca[i] - inv[i], cl[i]))
        nwc_list.append(ca[i] - cl[i])

    curr_dio = dio_list[-1] if dio_list else 0.0
    curr_dso = dso_list[-1] if dso_list else 0.0
    curr_dpo = dpo_list[-1] if dpo_list else 0.0
    curr_ccc = ccc_list[-1] if ccc_list else 0.0
    curr_cr = cr_list[-1] if cr_list else 1.0
    curr_qr = qr_list[-1] if qr_list else 1.0
    curr_nwc = nwc_list[-1] if nwc_list else 0.0

    # Interest-bearing debt (excluding op leases if provided)
    st_ib = [max(0.0, s - sl) for s, sl in zip(ds["st_debt"], ds["st_leases"])]
    lt_ib = [max(0.0, l - ll) for l, ll in zip(ds["lt_debt"], ds["lt_leases"])]
    ib_debt = [s + l for s, l in zip(st_ib, lt_ib)]
    total_debt = [s + l for s, l in zip(ds["st_debt"], ds["lt_debt"])]
    avg_ib = 0.5 * (ib_debt[-2] + ib_debt[-1]) if n_yrs >= 2 else ib_debt[-1]
    rd_pre = _safe_div(ds["interest_exp"][-1], avg_ib, 0.05)
    rd_pre = max(0.02, min(0.12, rd_pre)) if ds["interest_exp"][-1] > 0 else 0.045

    # Effective Tax Rate
    eff_tax = _safe_div(ds["tax_expense"][-1], ds["pretax_income"][-1], 0.24)
    eff_tax = max(0.10, min(0.35, eff_tax))
    rd_after = rd_pre * (1.0 - eff_tax)

    # Stress Test (+20% Inventory, +15 days DSO)
    avg_inv_last = 0.5 * (inv[-2] + inv[-1]) if n_yrs >= 2 else inv[-1]
    add_inv = 0.20 * avg_inv_last
    add_ar = _safe_div(rev[-1], 365.0) * 15.0
    stress_wc_needed = add_inv + add_ar
    stress_int_cost = stress_wc_needed * rd_pre
    ccc_15_release = max(0.0, (0.15 * curr_ccc) * _safe_div(cogs[-1], 365.0))

    # --- 3. LO3: Risk, CAPM Beta, WACC & Capital Structure ---
    rev_growths = [_safe_div(rev[i] - rev[i - 1], rev[i - 1]) for i in range(1, n_yrs) if rev[i - 1] > 0]
    rev_vol = statistics.stdev(rev_growths[-5:]) if len(rev_growths[-5:]) >= 2 else 0.10

    # Choose S&P 600 for small-caps (<$15B), S&P 500 for mid/large-caps (>=$15B)
    if mkt_cap < 15000.0 and market_ctx.get("sp600"):
        bench_series = market_ctx["sp600"]
        bench_label = "S&P 600"
    else:
        bench_series = market_ctx.get("sp500") or market_ctx.get("sp600") or []
        bench_label = "S&P 500"
    beta_l, r2, vol_ann, bench_vol = _compute_regression_beta(ds.get("monthly_prices", []), bench_series)

    rf = market_ctx.get("rf", 0.0414)
    d_val = ib_debt[-1]
    e_val = max(mkt_cap, 1e-6)
    de_mkt = _safe_div(d_val, e_val, 0.0)
    beta_u = _safe_div(beta_l, 1.0 + (1.0 - eff_tax) * de_mkt, beta_l)
    re = rf + beta_l * erp
    v_tot = d_val + e_val
    w_e = _safe_div(e_val, v_tot, 1.0)
    w_d = _safe_div(d_val, v_tot, 0.0)
    wacc = max(0.055, min(0.16, w_e * re + w_d * rd_after))

    tsr_vs_re = tsr_cagr - re

    # Capital Structure (W7)
    book_eq = ds["total_equity"][-1]
    book_de = _safe_div(total_debt[-1], book_eq, 9.99) if book_eq > 0 else 9.99
    debt_cap_book = _safe_div(total_debt[-1], total_debt[-1] + max(book_eq, 0.0), 0.5)
    ebit_last = ds["ebit"][-1]
    ebitda_last = ds["ebitda"][-1] if ds["ebitda"][-1] > 0 else max(ebit_last * 1.15, 1.0)
    int_cov = _safe_div(ebit_last, ds["interest_exp"][-1], 20.0) if ds["interest_exp"][-1] > 0 else 20.0
    net_debt = max(-ds["cash_st"][-1], ib_debt[-1] - ds["cash_st"][-1])
    nd_ebitda = _safe_div(net_debt, ebitda_last, 0.0)
    debt_headroom_3x = 3.0 * ebitda_last - net_debt

    # --- 4. Adaptive Multi-Method Valuation Engine ---
    # Base FCF: conservative blend of 3-yr avg and latest normalized FCF (reduces cyclical spikes)
    recent_fcfs = fcf[-3:] if len(fcf) >= 3 else fcf
    base_fcf = 0.5 * statistics.mean(recent_fcfs) + 0.5 * fcf[-1]
    if base_fcf <= 0:
        base_fcf = max(ebit_last * (1.0 - eff_tax) * 0.75, 1.0)

    # Conservative growth assumption: blended historical rev CAGR clamped [2.5%, 10.0%]
    g_fcf = max(0.025, min(0.10, rev_cagr * 0.55))
    g_term = 0.025
    # Floor DCF discount rate at max(WACC, 7.0%) to avoid terminal perpetuity blow-ups on low-WACC dealers
    wacc_eff = max(wacc, 0.070, g_term + 0.025)

    def run_dcf(fcf0, g5, r):
        pv = 0.0
        cf = fcf0
        for t in range(1, 6):
            cf = cf * (1.0 + g5)
            pv += cf / ((1.0 + r) ** t)
        tv = cf * (1.0 + g_term) / max(r - g_term, 0.02)
        pv_tv = tv / ((1.0 + r) ** 5)
        ev = pv + pv_tv
        eq_val = ev - net_debt
        return max(0.0, eq_val / shares)

    dcf_per_share = run_dcf(base_fcf, g_fcf, wacc_eff)

    # Adaptive DDM Router:
    # Classic DDM only works well when dividends represent primary capital return (payout >= 25% & divs >= 0.5*buybacks).
    # If zero dividends -> bypass DDM. If token dividend alongside huge buybacks -> compute Total Shareholder Payout DDM as memo & route main weights to DCF + Multiples.
    nonzero_divs = sum(1 for d in dps_vals[-5:] if d > 0)
    div_payout_ratio = _safe_div(div_paid[-1], max(ds["net_income"][-1], 1.0), 0.0)
    buyback_yield = _safe_div(buybacks[-1], mkt_cap, 0.0)
    div_yield = _safe_div(dps_vals[-1], live_price, 0.0)
    sh_yield = div_yield + buyback_yield

    ddm_active = (nonzero_divs >= 3) and (dps_vals[-1] > 0)
    ddm_per_share = None
    ddm_note = ""
    if ddm_active and div_payout_ratio >= 0.25 and div_paid[-1] >= 0.5 * max(buybacks[-1], 0.0):
        g_div = min(0.08, max(0.02, (dps_cagr if dps_cagr is not None else 0.04) * 0.65))
        ddm_per_share = round(dps_vals[-1] * (1.0 + g_term) / max(re - g_term, 0.025) +
                              dps_vals[-1] * 2.5 * max(g_div - g_term, 0.0) / max(re - g_term, 0.025), 2)
        w_dcf, w_ddm, w_mult = 0.45, 0.25, 0.30
        ddm_note = f"Income Dividend Payer ({div_yield*100:.2f}% yield, {div_payout_ratio*100:.0f}% payout): DDM weighted 25% alongside FCFF DCF (45%) & Multiples (30%)."
    elif ddm_active:
        # Token dividend + heavy buyback model (e.g. AAPL, GPI): compute Total Shareholder Distribution per share DDM as memo only
        tot_dist_ps = _safe_div(div_paid[-1] + max(0.0, buybacks[-1]), shares, dps_vals[-1])
        ddm_per_share = round(dps_vals[-1] * (1.0 + g_term) / max(re - g_term, 0.025), 2)
        w_dcf, w_ddm, w_mult = 0.60, 0.0, 0.40
        ddm_note = f"Token Dividend ({div_yield*100:.2f}% yield vs {buyback_yield*100:.2f}% buyback yield): Pure DPS DDM (${ddm_per_share}) understates buybacks, so DDM weight set to 0%; routed to FCFF DCF (60%) + Multiples (40%). Total Payout = ${tot_dist_ps:.2f}/sh."
    else:
        w_dcf, w_ddm, w_mult = 0.60, 0.0, 0.40
        ddm_note = "Zero Dividends Paid: DDM bypassed (0% weight). Routed cleanly to FCFF DCF (60%) + EV/EBITDA & P/E Multiples (40%)."

    # Relative Valuation (Quality- & Growth-Adjusted EV/EBITDA + P/E)
    ev_curr = mkt_cap + net_debt
    curr_ev_ebitda = _safe_div(ev_curr, ebitda_last, 10.0)
    curr_pe = _safe_div(live_price, ds["eps"][-1], 15.0) if ds["eps"][-1] > 0 else 20.0
    ebit_margin = _safe_div(ebit_last, rev[-1], 0.08)

    fair_ev_ebitda = max(7.5, min(26.0, 8.0 + rev_cagr * 30.0 + max(0.0, ebit_margin) * 28.0 - max(0.0, nd_ebitda - 3.0) * 0.6))
    if peer_analysis:
        fair_ev_ebitda = 0.6 * fair_ev_ebitda + 0.4 * max(7.5, min(26.0, peer_analysis["valuation"]["curr_ev_ebitda"]))
    mult_ev_sh = max(0.0, (fair_ev_ebitda * ebitda_last - net_debt) / shares)
    fair_pe = max(10.0, min(32.0, 11.0 + max(0.0, eps_cagr or rev_cagr) * 45.0 + max(0.0, ebit_margin) * 25.0))
    mult_pe_sh = max(0.0, ds["eps"][-1] * fair_pe) if ds["eps"][-1] > 0 else mult_ev_sh
    mult_per_share = 0.6 * mult_ev_sh + 0.4 * mult_pe_sh

    blended_fv = w_dcf * dcf_per_share + w_ddm * (ddm_per_share or 0.0) + w_mult * mult_per_share
    upside = _safe_div(blended_fv - live_price, live_price, 0.0)

    # --- 5. Monte Carlo Intrinsic Value (1,000 Trials) & Sensitivity ---
    rng = random.Random(42)
    mc_vals = []
    for _ in range(1000):
        g_sim = _norm_inv(rng.random(), g_fcf, 0.035)
        r_sim = max(0.045, _norm_inv(rng.random(), wacc_eff, 0.01))
        if r_sim <= g_term + 0.01:
            r_sim = g_term + 0.015
        fv_sim = w_dcf * run_dcf(base_fcf, g_sim, r_sim) + w_ddm * (ddm_per_share or 0.0) + w_mult * mult_per_share
        mc_vals.append(fv_sim)

    mc_mean = statistics.mean(mc_vals)
    mc_sorted = sorted(mc_vals)
    mc_p5 = mc_sorted[49]
    mc_p95 = mc_sorted[949]
    mc_sd = statistics.stdev(mc_vals)
    prob_undervalued = sum(1 for v in mc_vals if v > live_price) / 1000.0

    # 12 bins for histogram
    b_min, b_max = min(mc_vals), max(mc_vals)
    bw = (b_max - b_min) / 12.0 if b_max > b_min else 1.0
    bins = []
    for bi in range(12):
        lo_b = b_min + bi * bw
        hi_b = b_min + (bi + 1) * bw
        cnt = sum(1 for v in mc_vals if (lo_b <= v < hi_b) or (bi == 11 and lo_b <= v <= hi_b))
        bins.append({"from": round(lo_b, 1), "to": round(hi_b, 1), "count": cnt})

    # Sensitivity matrix (g_fcf -3pp, base, +3pp vs wacc -1.5pp, base, +1.5pp)
    sens_matrix = []
    for dg in (-0.03, 0.0, 0.03):
        row = []
        for dr in (-0.015, 0.0, 0.015):
            r_t = max(0.045, wacc_eff + dr)
            fv_t = w_dcf * run_dcf(base_fcf, g_fcf + dg, r_t) + w_ddm * (ddm_per_share or 0.0) + w_mult * mult_per_share
            row.append(round(fv_t, 2))
        sens_matrix.append(row)

    # --- 6. Technicals & Long-Only 5-Pillar Scoring (0..100) ---
    tech = _compute_technicals(ds.get("daily_prices", []), live_price, ds.get("high52w"), ds.get("low52w"))

    # Pillar 1: Quality & Value Creation (0..20)
    s_p1 = 0.0
    if tsr_vs_re > 0.05: s_p1 += 8.0
    elif tsr_vs_re > 0: s_p1 += 5.0
    else: s_p1 += 2.0
    if rev_cagr > 0.10: s_p1 += 6.0
    elif rev_cagr > 0.04: s_p1 += 4.0
    if payout_fcf_5y <= 1.0 and total_fcf_5y > 0: s_p1 += 6.0
    elif payout_fcf_5y <= 1.25: s_p1 += 3.5

    # Pillar 2: Working Capital & Liquidity (0..20)
    s_p2 = 0.0
    if curr_nwc > 0: s_p2 += 7.0
    if curr_cr >= 1.2: s_p2 += 6.0
    elif curr_cr >= 1.0: s_p2 += 4.5
    else: s_p2 += 1.0
    if curr_ccc <= 45: s_p2 += 7.0
    elif curr_ccc <= 65: s_p2 += 4.5
    else: s_p2 += 2.0

    # Pillar 3: Risk & Solvency Guardrail (0..20)
    s_p3 = 0.0
    if nd_ebitda <= 2.0: s_p3 += 9.0
    elif nd_ebitda <= 3.5: s_p3 += 6.0
    elif nd_ebitda <= 5.5: s_p3 += 3.0
    if int_cov >= 6.0: s_p3 += 7.0
    elif int_cov >= 3.0: s_p3 += 4.0
    if vol_ann <= 0.28: s_p3 += 4.0
    elif vol_ann <= 0.40: s_p3 += 2.5

    # Pillar 4: Valuation & Monte Carlo Safety (0..25)
    s_p4 = max(0.0, min(15.0, (upside + 0.10) * 35.0)) + prob_undervalued * 10.0

    # Pillar 5: Long-Only Trend Confirmation (0..15)
    s_p5 = tech["trend_score"]

    total_score = round(s_p1 + s_p2 + s_p3 + s_p4 + s_p5, 1)

    # Long Signal Decision Rules
    solvency_ok = (nd_ebitda <= 5.5 and int_cov >= 2.5)
    if total_score >= 68 and upside >= 0.12 and prob_undervalued >= 0.65 and tech["trend_score"] >= 9.0 and solvency_ok:
        signal = "BUY LONG"
        action_summary = "Strong fundamentals + undervalued on DCF/MC + constructive long trend."
    elif total_score >= 54 and upside >= 0.05 and solvency_ok:
        signal = "WATCHLIST (WAIT FOR ENTRY)"
        if tech["trend_score"] < 9.0:
            action_summary = "Attractive intrinsic value, but stock is below 50/200-DMA; wait for trend reclaim before buying long."
        elif nd_ebitda > 3.5:
            action_summary = "Good business & upside, but elevated leverage (>3.5x Net Debt/EBITDA); accumulate only on pullback or deleveraging."
        else:
            action_summary = "Solid quality; wait for better margin of safety."
    else:
        signal = "AVOID (LONG)"
        action_summary = "Insufficient valuation upside, weak liquidity/solvency cushion, or broken downtrend for a long-only trade."

    # Volatility-Adjusted Position Sizing (Target 1.0% portfolio volatility contribution, capped at 15%)
    pos_size_pct = min(15.0, max(2.0, round(_safe_div(0.035, max(vol_ann, 0.15), 0.08) * 100.0, 1)))
    stop_loss = round(min(live_price * 0.88, tech["sma200"] * 0.94 if tech["sma200"] > 0 else live_price * 0.88), 2)
    target_exit = round(max(blended_fv, live_price * 1.15), 2)

    return {
        "symbol": ds["symbol"],
        "name": ds["name"],
        "source": ds.get("source", ""),
        "years": yrs,
        "live_price": round(live_price, 2),
        "market_cap": round(mkt_cap, 1),
        "signal": signal,
        "score": total_score,
        "action_summary": action_summary,
        "pillars": {
            "quality_value": round(s_p1, 1),
            "working_capital": round(s_p2, 1),
            "solvency_risk": round(s_p3, 1),
            "valuation_mc": round(s_p4, 1),
            "technical_trend": round(s_p5, 1),
        },
        "lo1": {
            "rev_cagr": round(rev_cagr, 4),
            "eps_cagr": round(eps_cagr, 4) if eps_cagr is not None else None,
            "px_cagr": round(px_cagr, 4),
            "tsr_cagr": round(tsr_cagr, 4),
            "capex_rev_5y": round(capex_rev_5y, 4),
            "acq_assets_5y": round(acq_assets_5y, 4),
            "capex_ocf_5y": round(capex_ocf_5y, 4),
            "payout_fcf_5y": round(payout_fcf_5y, 4),
            "shareholder_yield": round(sh_yield, 4),
            "div_yield": round(div_yield, 4),
            "buyback_yield": round(buyback_yield, 4),
        },
        "lo2": {
            "dio": round(curr_dio, 2),
            "dso": round(curr_dso, 2),
            "dpo": round(curr_dpo, 2),
            "ccc": round(curr_ccc, 2),
            "current_ratio": round(curr_cr, 2),
            "quick_ratio": round(curr_qr, 2),
            "nwc": round(curr_nwc, 1),
            "ccc_history": [round(x, 2) for x in ccc_list],
            "ccc_15_cash_release": round(ccc_15_release, 1),
            "stress_wc_needed": round(stress_wc_needed, 1),
            "stress_interest_cost": round(stress_int_cost, 1),
        },
        "lo3": {
            "bench_label": bench_label,
            "rev_vol": round(rev_vol, 4),
            "beta_l": round(beta_l, 3),
            "beta_u": round(beta_u, 3),
            "r2": round(r2, 3),
            "vol_ann": round(vol_ann, 4),
            "rf": round(rf, 4),
            "re": round(re, 4),
            "rd_pre": round(rd_pre, 4),
            "rd_after": round(rd_after, 4),
            "eff_tax": round(eff_tax, 4),
            "wacc": round(wacc, 4),
            "tsr_vs_re": round(tsr_vs_re, 4),
            "book_de": round(book_de, 2),
            "mkt_de": round(de_mkt, 2),
            "debt_cap_book": round(debt_cap_book, 4),
            "int_cov": round(int_cov, 2),
            "nd_ebitda": round(nd_ebitda, 2),
            "debt_headroom_3x": round(debt_headroom_3x, 1),
        },
        "valuation": {
            "dcf_per_share": round(dcf_per_share, 2),
            "ddm_active": ddm_active,
            "ddm_per_share": ddm_per_share,
            "ddm_note": ddm_note,
            "mult_per_share": round(mult_per_share, 2),
            "curr_ev_ebitda": round(curr_ev_ebitda, 2),
            "fair_ev_ebitda": round(fair_ev_ebitda, 2),
            "curr_pe": round(curr_pe, 2),
            "weights": {"dcf": w_dcf, "ddm": w_ddm, "multiples": w_mult},
            "blended_fv": round(blended_fv, 2),
            "upside": round(upside, 4),
            "base_fcf": round(base_fcf, 1),
            "g_fcf": round(g_fcf, 4),
            "sens_matrix": sens_matrix,
        },
        "monte_carlo": {
            "mean": round(mc_mean, 2),
            "sd": round(mc_sd, 2),
            "p5": round(mc_p5, 2),
            "p95": round(mc_p95, 2),
            "prob_undervalued": round(prob_undervalued, 4),
            "bins": bins,
        },
        "technicals": tech,
        "trade_plan": {
            "position_size_pct": pos_size_pct,
            "stop_loss": stop_loss,
            "target_exit": target_exit,
            "risk_reward": round(_safe_div(target_exit - live_price, max(live_price - stop_loss, 0.01), 0.0), 2),
        },
        "statements": {
            "years": yrs[-5:],
            "revenue": [round(x, 1) for x in rev[-5:]],
            "ebit": [round(x, 1) for x in ds["ebit"][-5:]],
            "net_income": [round(x, 1) for x in ds["net_income"][-5:]],
            "fcf": [round(x, 1) for x in fcf[-5:]],
            "total_debt": [round(x, 1) for x in total_debt[-5:]],
            "cash_st": [round(x, 1) for x in ds["cash_st"][-5:]],
            "dps": [round(x, 2) for x in dps_vals[-5:]],
            "daily_prices": ds.get("daily_prices", [])[-180:],
        },
    }
