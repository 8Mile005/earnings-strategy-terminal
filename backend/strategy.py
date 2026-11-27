"""Strategy rule evaluation and scoring engine based on the Earnings Timetable filters."""

from __future__ import annotations

from typing import Any, Dict, List


def evaluate_strategy(stock: Dict[str, Any], settings: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate a stock snapshot against the configured earnings strategy filters."""
    passed_rules: List[str] = []
    failed_rules: List[str] = []

    def check(rule_name: str, condition: bool, known: bool = True) -> None:
        if not known:
            return
        if condition:
            passed_rules.append(rule_name)
        else:
            failed_rules.append(rule_name)

    price = stock.get("price")
    min_p = float(settings.get("min_price", 5.0))
    max_p = float(settings.get("max_price", 2000.0))
    check("Price Range", price is not None and min_p <= price <= max_p, price is not None)

    rsi = stock.get("rsi")
    rsi_min = float(settings.get("rsi_min", 35.0))
    rsi_max = float(settings.get("rsi_max", 65.0))
    check("RSI Zone", rsi is not None and rsi_min <= rsi <= rsi_max, rsi is not None)

    adx = stock.get("adx")
    adx_min = float(settings.get("adx_min", 12.0))
    adx_max = float(settings.get("adx_max", 45.0))
    check("ADX Range", adx is not None and adx_min <= adx <= adx_max, adx is not None)

    dmi = stock.get("dmi")
    dmi_min = float(settings.get("dmi_min", -15.0))
    dmi_max = float(settings.get("dmi_max", 15.0))
    check("DMI Balance", dmi is not None and dmi_min <= dmi <= dmi_max, dmi is not None)

    above_ema = stock.get("above_ema_200")
    if settings.get("require_above_ema200", False):
        check("Above EMA 200", above_ema is True, above_ema is not None)
    elif above_ema is not None:
        # Soft check still counted in overall score
        check("Above EMA 200", above_ema is True, True)

    rel_vol_ratio = stock.get("rel_vol_ratio")
    rel_thresh = float(settings.get("rel_vol_good_threshold", 1.0))
    if rel_vol_ratio is not None:
        is_good = rel_vol_ratio >= rel_thresh
        stock["rel_vol_label"] = "GOOD" if is_good else "BAD"
        if settings.get("require_good_rel_vol", False) or True:
            check("Relative Volume", is_good, True)

    ev = stock.get("earnings_volatility")
    min_ev = float(settings.get("min_earnings_vol", 3.0))
    check("Earnings Volatility", ev is not None and ev >= min_ev, ev is not None)

    vw = stock.get("volatility_weekly")
    max_vw = float(settings.get("max_weekly_vol", 10.0))
    check("Weekly Volatility", vw is not None and vw <= max_vw, vw is not None)

    inst = stock.get("inst_ownership")
    min_inst = float(settings.get("min_inst_ownership", 30.0))
    check("Institutional Ownership", inst is not None and inst >= min_inst, inst is not None)

    sf = stock.get("short_float")
    max_sf = float(settings.get("max_short_float", 15.0))
    check("Short Float Cap", sf is not None and sf <= max_sf, sf is not None)

    po = stock.get("perf_others_score")
    min_po = int(settings.get("min_perf_others", 3))
    check("Perf Others Score", po is not None and po >= min_po, po is not None)

    total_checked = len(passed_rules) + len(failed_rules)
    score = len(passed_rules)

    # Hard blockers if user explicitly toggled strict enforcement
    hard_fail = False
    if settings.get("require_above_ema200") and above_ema is False:
        hard_fail = True
    if settings.get("require_good_rel_vol") and stock.get("rel_vol_label") == "BAD":
        hard_fail = True
    if price is not None and not (min_p <= price <= max_p):
        hard_fail = True

    ratio = (score / total_checked) if total_checked > 0 else 0.0
    if not hard_fail and ratio >= 0.75:
        status = "PASS"
    elif not hard_fail and ratio >= 0.55:
        status = "WATCHLIST"
    else:
        status = "FAIL"

    enriched = dict(stock)
    enriched["strategy_score"] = score
    enriched["strategy_max_score"] = total_checked
    enriched["strategy_status"] = status
    enriched["passed_rules"] = passed_rules
    enriched["failed_rules"] = failed_rules
    return enriched
