"""FastAPI backend for EarningsEdge Strategy Terminal."""

from __future__ import annotations

import csv
import io
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .database import (
    compute_analytics,
    db_backend_label,
    get_scan_runs,
    get_settings,
    init_db,
    query_history,
    save_scan_snapshot,
    save_settings,
    update_record_journal,
    update_record_outcome,
)
from .market_data import (
    compute_outcome_for_record,
    enrich_ticker,
    scan_upcoming_earnings,
)
from . import acf_analyzer, acf_data_fetcher
from .strategy import evaluate_strategy

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"

app = FastAPI(title="EarningsEdge Strategy Terminal", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Keep latest live scan in memory so re-filtering in UI is instantaneous
_LATEST_SCAN_CACHE: Dict[str, Any] = {
    "scanned_at": None,
    "raw_stocks": [],
}


@app.on_event("startup")
def on_startup() -> None:
    init_db()


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class ScanRequest(BaseModel):
    lookahead_days: Optional[int] = None
    save_to_history: Optional[bool] = None
    only_save_matching: bool = False
    only_save_passed: bool = True
    force_refresh: bool = False


class JournalUpdateRequest(BaseModel):
    user_taken: Optional[bool] = None
    user_entry_price: Optional[float] = None
    user_exit_price: Optional[float] = None
    user_notes: Optional[str] = None


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    history = query_history(limit=5000)
    runs = get_scan_runs(limit=5)
    return {
        "status": "ok",
        "db_backend": db_backend_label(),
        "history_count": len(history),
        "latest_run": runs[0] if runs else None,
        "cached_scan_at": _LATEST_SCAN_CACHE["scanned_at"],
    }


@app.get("/api/settings")
def api_get_settings() -> Dict[str, Any]:
    return get_settings()


@app.post("/api/settings")
def api_save_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    updated = save_settings(payload)
    # Re-evaluate cached stocks if present so UI updates cleanly
    evaluated = [evaluate_strategy(s, updated) for s in _LATEST_SCAN_CACHE.get("raw_stocks", [])]
    return {"settings": updated, "reevaluated_stocks": evaluated}


@app.post("/api/scan")
def api_run_scan(req: ScanRequest) -> Dict[str, Any]:
    settings = get_settings()
    lookahead = req.lookahead_days if req.lookahead_days is not None else int(settings.get("lookahead_days", 7))
    rel_thresh = float(settings.get("rel_vol_good_threshold", 1.0))
    exchanges = settings.get("exchanges", ["NYSE", "NASDAQ", "AMEX"])

    if req.force_refresh or not _LATEST_SCAN_CACHE["raw_stocks"]:
        raw_stocks = scan_upcoming_earnings(
            lookahead_days=lookahead,
            rel_vol_threshold=rel_thresh,
            allowed_exchanges=exchanges,
        )
        _LATEST_SCAN_CACHE["raw_stocks"] = raw_stocks
        _LATEST_SCAN_CACHE["scanned_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    else:
        raw_stocks = _LATEST_SCAN_CACHE["raw_stocks"]

    evaluated = [evaluate_strategy(s, settings) for s in raw_stocks]
    evaluated.sort(
        key=lambda x: (
            x.get("days_before_earnings", 99),
            {"PASS": 0, "WATCHLIST": 1, "FAIL": 2}.get(x.get("strategy_status", "FAIL"), 3),
            -(x.get("strategy_score") or 0),
            x.get("ticker") or "",
        )
    )

    should_save = (
        req.save_to_history
        if req.save_to_history is not None
        else bool(settings.get("auto_save_history", True))
    )
    scan_run_id = None
    if should_save and evaluated:
        dates = [s["earnings_date"] for s in evaluated if s.get("earnings_date")]
        w_start = min(dates) if dates else datetime.now().strftime("%Y-%m-%d")
        w_end = max(dates) if dates else w_start
        scan_run_id = save_scan_snapshot(
            window_start=w_start,
            window_end=w_end,
            records=evaluated,
            settings=settings,
            only_save_matching=req.only_save_matching,
            only_save_passed=req.only_save_passed,
        )

    summary = {
        "total": len(evaluated),
        "passed": sum(1 for s in evaluated if s["strategy_status"] == "PASS"),
        "watchlist": sum(1 for s in evaluated if s["strategy_status"] == "WATCHLIST"),
        "fail": sum(1 for s in evaluated if s["strategy_status"] == "FAIL"),
        "tomorrow_total": sum(1 for s in evaluated if s.get("days_before_earnings") == 1),
        "tomorrow_matching": sum(
            1
            for s in evaluated
            if s.get("days_before_earnings") == 1 and s["strategy_status"] in ("PASS", "WATCHLIST")
        ),
        "bmo_count": sum(1 for s in evaluated if s.get("report_timing") == "BMO"),
        "amc_count": sum(1 for s in evaluated if s.get("report_timing") == "AMC"),
        "scanned_at": _LATEST_SCAN_CACHE["scanned_at"],
        "scan_run_id": scan_run_id,
    }

    return {
        "summary": summary,
        "settings": settings,
        "stocks": evaluated,
    }


@app.get("/api/scan/cached")
def api_get_cached_scan() -> Dict[str, Any]:
    settings = get_settings()
    raw_stocks = _LATEST_SCAN_CACHE.get("raw_stocks", [])
    evaluated = [evaluate_strategy(s, settings) for s in raw_stocks]
    summary = {
        "total": len(evaluated),
        "passed": sum(1 for s in evaluated if s["strategy_status"] == "PASS"),
        "watchlist": sum(1 for s in evaluated if s["strategy_status"] == "WATCHLIST"),
        "fail": sum(1 for s in evaluated if s["strategy_status"] == "FAIL"),
        "tomorrow_total": sum(1 for s in evaluated if s.get("days_before_earnings") == 1),
        "tomorrow_matching": sum(
            1
            for s in evaluated
            if s.get("days_before_earnings") == 1 and s["strategy_status"] in ("PASS", "WATCHLIST")
        ),
        "bmo_count": sum(1 for s in evaluated if s.get("report_timing") == "BMO"),
        "amc_count": sum(1 for s in evaluated if s.get("report_timing") == "AMC"),
        "scanned_at": _LATEST_SCAN_CACHE.get("scanned_at"),
    }
    return {
        "summary": summary,
        "settings": settings,
        "stocks": evaluated,
    }


@app.get("/api/ticker/{symbol}")
def api_get_ticker_detail(symbol: str, earnings_date: Optional[str] = None, timing: Optional[str] = None) -> Dict[str, Any]:
    settings = get_settings()
    rel_thresh = float(settings.get("rel_vol_good_threshold", 1.0))
    base = {"earnings_date": earnings_date, "report_timing": timing or "TBD"}
    detail = enrich_ticker(symbol.upper(), base_item=base, rel_vol_threshold=rel_thresh, include_chart=True)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Could not fetch market data for {symbol.upper()}")
    return evaluate_strategy(detail, settings)


@app.get("/api/acf/analyze")
def api_acf_analyze(symbol: str = Query(default="GPI"), peer: str = Query(default="")) -> Dict[str, Any]:
    sym = symbol.strip().upper() or "GPI"
    peer_sym = peer.strip().upper()
    try:
        ctx = acf_data_fetcher.fetch_market_context()
        peer_res = None
        if peer_sym and peer_sym != sym:
            peer_ds = acf_data_fetcher.fetch_company_dataset(peer_sym)
            peer_res = acf_analyzer.analyze_company(peer_ds, ctx)
        ds = acf_data_fetcher.fetch_company_dataset(sym)
        res = acf_analyzer.analyze_company(ds, ctx, peer_analysis=peer_res)
        return {"main": res, "peer": peer_res, "rf": ctx["rf"]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/acf/screen")
def api_acf_screen(tickers: str = Query(default="GPI,ABG,LAD,AN,PAG,AAPL,MSFT,AMZN,KO")) -> Dict[str, Any]:
    sym_list = [t.strip().upper() for t in tickers.split(",") if t.strip()][:15]
    try:
        ctx = acf_data_fetcher.fetch_market_context()
        rows = []
        for sym in sym_list:
            try:
                ds = acf_data_fetcher.fetch_company_dataset(sym)
                r = acf_analyzer.analyze_company(ds, ctx)
                rows.append(
                    {
                        "symbol": r["symbol"],
                        "name": r["name"],
                        "price": r["live_price"],
                        "fair_value": r["valuation"]["blended_fv"],
                        "upside": r["valuation"]["upside"],
                        "mc_prob": r["monte_carlo"]["prob_undervalued"],
                        "ddm_active": r["valuation"]["ddm_active"],
                        "ddm_weight": r["valuation"]["weights"]["ddm"],
                        "ccc": r["lo2"]["ccc"],
                        "nd_ebitda": r["lo3"]["nd_ebitda"],
                        "wacc": r["lo3"]["wacc"],
                        "tsr_cagr": r["lo1"]["tsr_cagr"],
                        "trend": r["technicals"]["trend_state"],
                        "score": r["score"],
                        "signal": r["signal"],
                    }
                )
            except Exception as inner_e:
                rows.append({"symbol": sym, "error": str(inner_e), "score": -1})
        rows.sort(key=lambda x: x.get("score", -1), reverse=True)
        return {"results": rows, "rf": ctx["rf"]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/history")
def api_get_history(
    status: Optional[str] = Query(default=None),
    ticker: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    only_taken: bool = Query(default=False),
    limit: int = Query(default=500, le=5000),
) -> Dict[str, Any]:
    records = query_history(
        status=status,
        ticker=ticker,
        date_from=date_from,
        date_to=date_to,
        only_taken=only_taken,
        limit=limit,
    )
    runs = get_scan_runs(limit=20)
    return {"records": records, "runs": runs}


@app.post("/api/history/refresh-outcomes")
def api_refresh_outcomes(limit: int = 120) -> Dict[str, Any]:
    """Fetch post-scan and post-earnings returns for stored historical records."""
    records = query_history(limit=limit)
    today_str = datetime.now().strftime("%Y-%m-%d")
    eligible = [
        r for r in records
        if r.get("price_at_scan") and (r.get("earnings_date") or "9999-99-99") <= today_str
    ]
    # Also refresh current_return_pct for upcoming/recent scans
    if not eligible:
        eligible = [r for r in records if r.get("price_at_scan")][:50]

    updated_count = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {
            pool.submit(
                compute_outcome_for_record,
                r["ticker"],
                r["earnings_date"],
                r["price_at_scan"],
            ): r["id"]
            for r in eligible
        }
        for fut in as_completed(futures):
            rec_id = futures[fut]
            outcome = fut.result()
            if outcome:
                update_record_outcome(rec_id, outcome)
                updated_count += 1

    return {
        "checked": len(eligible),
        "updated": updated_count,
        "analytics": compute_analytics(),
    }


@app.patch("/api/history/{record_id}/journal")
def api_update_journal(record_id: int, req: JournalUpdateRequest) -> Dict[str, Any]:
    updated = update_record_journal(
        record_id=record_id,
        user_taken=req.user_taken,
        user_entry_price=req.user_entry_price,
        user_exit_price=req.user_exit_price,
        user_notes=req.user_notes,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="History record not found")
    return updated


@app.get("/api/analytics")
def api_get_analytics() -> Dict[str, Any]:
    return compute_analytics()


@app.get("/api/export/csv")
def api_export_csv(source: str = Query(default="history")) -> StreamingResponse:
    output = io.StringIO()
    writer = csv.writer(output)

    headers = [
        "Earnings Date",
        "Timing",
        "Days Before",
        "Ticker",
        "Exchange",
        "Price",
        "Perf Quarter (%)",
        "Earnings Volatility (%)",
        "DMI",
        "ADX",
        "RSI",
        "Relative Volume",
        "Rel Vol Ratio",
        "Volatility Weekly (%)",
        "EMA 200",
        "Shares Float (M)",
        "Inst Ownership (%)",
        "Short Float (%)",
        "Perf Others",
        "Strategy Status",
        "Strategy Score",
        "Pre-Earnings Return (%)",
        "Post-1D Return (%)",
        "Post-5D Return (%)",
        "Scan Date",
        "User Notes",
    ]
    writer.writerow(headers)

    if source == "live" and _LATEST_SCAN_CACHE.get("raw_stocks"):
        settings = get_settings()
        rows = [evaluate_strategy(s, settings) for s in _LATEST_SCAN_CACHE["raw_stocks"]]
        for r in rows:
            writer.writerow(
                [
                    r.get("earnings_date"),
                    r.get("report_timing"),
                    r.get("days_before_earnings"),
                    r.get("ticker"),
                    r.get("exchange"),
                    r.get("price"),
                    r.get("perf_quarter"),
                    r.get("earnings_volatility"),
                    r.get("dmi"),
                    r.get("adx"),
                    r.get("rsi"),
                    r.get("rel_vol_label"),
                    r.get("rel_vol_ratio"),
                    r.get("volatility_weekly"),
                    r.get("ema_200"),
                    r.get("shares_float"),
                    r.get("inst_ownership"),
                    r.get("short_float"),
                    f"{r.get('perf_others_score')}/{r.get('perf_others_total', 6)}" if r.get("perf_others_score") is not None else "",
                    r.get("strategy_status"),
                    f"{r.get('strategy_score')}/{r.get('strategy_max_score')}",
                    "",
                    "",
                    "",
                    datetime.now().strftime("%Y-%m-%d"),
                    "",
                ]
            )
    else:
        rows = query_history(limit=5000)
        for r in rows:
            writer.writerow(
                [
                    r.get("earnings_date"),
                    r.get("report_timing"),
                    r.get("days_before_earnings"),
                    r.get("ticker"),
                    r.get("exchange"),
                    r.get("price_at_scan"),
                    r.get("perf_quarter"),
                    r.get("earnings_volatility"),
                    r.get("dmi"),
                    r.get("adx"),
                    r.get("rsi"),
                    r.get("rel_vol_label"),
                    r.get("rel_vol_ratio"),
                    r.get("volatility_weekly"),
                    r.get("ema_200"),
                    r.get("shares_float"),
                    r.get("inst_ownership"),
                    r.get("short_float"),
                    f"{r.get('perf_others_score')}/{r.get('perf_others_total', 6)}" if r.get("perf_others_score") is not None else "",
                    r.get("strategy_status"),
                    f"{r.get('strategy_score')}/{r.get('strategy_max_score')}",
                    r.get("pre_earnings_return_pct"),
                    r.get("post_1d_return_pct"),
                    r.get("post_5d_return_pct"),
                    r.get("scan_date"),
                    r.get("user_notes") or "",
                ]
            )

    output.seek(0)
    filename = f"earnings_strategy_{source}_{datetime.now().strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
