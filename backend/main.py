"""FastAPI backend for EarningsEdge Strategy Terminal & ACF 10-K Engine."""

from __future__ import annotations

import csv
import io
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import acf_analyzer, acf_data_fetcher, bullish_patterns
from .agent import main_agent
from .alerts import send_push_alert
from .backtester import run_custom_strategy_backtest
from .macro_news import fetch_macro_environment
from .recommendation_agent import recommendation_agent
from .research_summary import TWO_YEAR_RESEARCH_BENCHMARKS, build_live_financial_scorecard
from .terminal_chart import build_terminal_chart_payload
from .test5k_agent import test5k_agent
from .database import (
    compute_analytics,
    db_backend_label,
    delete_user_journal_trade,
    get_scan_runs,
    get_settings,
    init_db,
    list_test5k_trades,
    query_history,
    reset_test5k_account,
    save_settings,
    update_joint_journal_trade,
    update_record_journal,
    update_test5k_account,
)
from .market_data import enrich_ticker, ny_today
from .strategy import evaluate_strategy

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    main_agent.start_background_loop()
    recommendation_agent.warm_in_background(delay_sec=12.0)
    test5k_agent.start_background_loop(initial_delay_sec=18.0)
    try:
        yield
    finally:
        test5k_agent.stop()
        main_agent.stop()


app = FastAPI(title="EarningsEdge Strategy Terminal", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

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
        "cached_scan_at": main_agent.scanned_at,
        "agent_state": main_agent.state,
        "ny_today": ny_today().strftime("%Y-%m-%d"),
    }


@app.get("/api/agent/status")
def api_agent_status() -> Dict[str, Any]:
    return main_agent.get_status()


@app.post("/api/agent/run")
def api_agent_run(force_refresh: bool = True, refresh_outcomes: bool = True) -> Dict[str, Any]:
    return main_agent.run_cycle(
        force_refresh=force_refresh,
        refresh_outcomes=refresh_outcomes,
        only_save_passed=True,
    )


@app.get("/api/settings")
def api_get_settings() -> Dict[str, Any]:
    return get_settings()


@app.post("/api/settings")
def api_save_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    updated = save_settings(payload)
    evaluated = main_agent.get_evaluated_stocks(updated)
    return {"settings": updated, "reevaluated_stocks": evaluated}


@app.post("/api/scan")
def api_run_scan(req: ScanRequest) -> Dict[str, Any]:
    return main_agent.run_cycle(
        force_refresh=req.force_refresh,
        lookahead_days=req.lookahead_days,
        save_to_history=req.save_to_history,
        only_save_matching=req.only_save_matching,
        only_save_passed=req.only_save_passed,
        refresh_outcomes=False,
    )


@app.get("/api/scan/cached")
def api_get_cached_scan() -> Dict[str, Any]:
    settings = get_settings()
    evaluated = main_agent.get_evaluated_stocks(settings)
    summary = {
        "total": len(evaluated),
        "passed": sum(1 for s in evaluated if s["strategy_status"] == "PASS"),
        "watchlist": sum(1 for s in evaluated if s["strategy_status"] == "WATCHLIST"),
        "fail": sum(1 for s in evaluated if s["strategy_status"] == "FAIL"),
        "today_total": sum(1 for s in evaluated if s.get("days_before_earnings") == 0),
        "today_passed": sum(
            1 for s in evaluated if s.get("days_before_earnings") == 0 and s["strategy_status"] == "PASS"
        ),
        "tomorrow_total": sum(1 for s in evaluated if s.get("days_before_earnings") == 1),
        "tomorrow_matching": sum(
            1 for s in evaluated if s.get("days_before_earnings") == 1 and s["strategy_status"] == "PASS"
        ),
        "bmo_count": sum(1 for s in evaluated if s.get("report_timing") == "BMO"),
        "amc_count": sum(1 for s in evaluated if s.get("report_timing") == "AMC"),
        "scanned_at": main_agent.scanned_at,
        "ny_today": ny_today().strftime("%Y-%m-%d"),
    }
    return {
        "summary": summary,
        "settings": settings,
        "stocks": evaluated,
        "agent": main_agent.get_status(),
    }


@app.get("/api/ticker/{symbol}")
def api_get_ticker_detail(
    symbol: str,
    earnings_date: Optional[str] = None,
    timing: Optional[str] = None,
) -> Dict[str, Any]:
    sym = symbol.upper()
    settings = get_settings()
    rel_thresh = float(settings.get("rel_vol_good_threshold", 1.0))

    # Reuse known calendar info from MainMarketAgent cache if omitted
    cached_match = next((s for s in main_agent.raw_stocks if s.get("ticker") == sym), None)
    base = {
        "earnings_date": earnings_date or (cached_match or {}).get("earnings_date"),
        "report_timing": timing or (cached_match or {}).get("report_timing") or "TBD",
        "sources": (cached_match or {}).get("sources") or [],
    }
    detail = enrich_ticker(sym, base_item=base, rel_vol_threshold=rel_thresh, include_chart=True)
    if not detail or detail.get("_rejected"):
        detail = enrich_ticker(sym, base_item=None, rel_vol_threshold=rel_thresh, include_chart=True)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Could not fetch market data for {sym}")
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


@app.get("/api/bullish/analyze")
def api_bullish_analyze(
    symbol: str = Query(default="AAPL"),
    lookback_days: int = Query(default=5, ge=1, le=20),
    timeframe: str = Query(default="1d"),
) -> Dict[str, Any]:
    res = bullish_patterns.analyze_bullish_symbol(symbol, lookback_days=lookback_days, timeframe=timeframe)
    if res.get("error"):
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.get("/api/terminal/chart")
def api_terminal_chart(
    symbol: str = Query(default="AAPL"),
    timeframe: str = Query(default="1d"),
) -> Dict[str, Any]:
    res = build_terminal_chart_payload(symbol, timeframe=timeframe)
    if res.get("error"):
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.get("/api/bullish/screen")
def api_bullish_screen(
    tickers: str = Query(default="AAPL,MSFT,NVDA,META,LLY,TSM,AMZN,GOOGL,AMD,AVGO,MA,NFLX"),
    lookback_days: int = Query(default=5, ge=1, le=20),
) -> Dict[str, Any]:
    sym_list = [t.strip().upper() for t in tickers.split(",") if t.strip()][:30]
    if not sym_list:
        raise HTTPException(status_code=400, detail="Provide at least one ticker.")
    results = bullish_patterns.screen_bullish_basket(sym_list, lookback_days=lookback_days)
    return {"lookback_days": lookback_days, "results": results}


@app.get("/api/bullish/library")
def api_bullish_library() -> Dict[str, Any]:
    return bullish_patterns.get_pattern_leaderboard()


@app.get("/api/recommendations")
def api_get_recommendations(
    tickers: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    sym_list = [t.strip().upper() for t in tickers.split(",") if t.strip()] if tickers else None
    try:
        if sym_list:
            res = recommendation_agent.run_basket_recommendations(force_refresh=False, custom_tickers=sym_list)
            return {**res, "warming": False}
        return recommendation_agent.get_cached_or_start(force_refresh=False)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/recommendations/run")
def api_run_recommendations(
    tickers: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    sym_list = [t.strip().upper() for t in tickers.split(",") if t.strip()] if tickers else None
    try:
        if sym_list:
            res = recommendation_agent.run_basket_recommendations(force_refresh=True, custom_tickers=sym_list)
            return {**res, "warming": False}
        return recommendation_agent.get_cached_or_start(force_refresh=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/recommendations/analyze")
def api_analyze_recommendation(
    symbol: str = Query(default="NVDA"),
    entry_mode: str = Query(default="market"),
) -> Dict[str, Any]:
    mode = entry_mode if entry_mode in ("market", "pullback", "auto") else "market"
    res = recommendation_agent.analyze_symbol(symbol, entry_mode=mode)
    if res.get("error"):
        raise HTTPException(status_code=404, detail=res["error"])
    return res


@app.get("/api/macro")
def api_get_macro_news(refresh: bool = Query(default=False)) -> Dict[str, Any]:
    try:
        return fetch_macro_environment(force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/recommendations/long-suggest")
def api_get_long_suggestions() -> Dict[str, Any]:
    try:
        return recommendation_agent.get_long_suggestions_or_start(force_refresh=False, record_to_journal=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/recommendations/long-suggest/run")
def api_run_long_suggestions() -> Dict[str, Any]:
    try:
        return recommendation_agent.get_long_suggestions_or_start(force_refresh=True, record_to_journal=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/joint-journal/suggest-long")
def api_journal_suggest_long() -> Dict[str, Any]:
    try:
        res = recommendation_agent.get_long_suggestions_or_start(force_refresh=True, record_to_journal=True)
        return {**res, "journal": test5k_agent.get_joint_journal_payload()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


class Test5KExecuteRequest(BaseModel):
    symbol: str
    strategy_name: Optional[str] = None
    entry_mode: str = "market"


class Test5KSettingsRequest(BaseModel):
    auto_enabled: Optional[bool] = None
    max_positions: Optional[int] = None
    risk_pct_per_trade: Optional[float] = None
    exit_profile: Optional[str] = None


class BacktestRequest(BaseModel):
    symbols: Optional[list[str]] = None
    rsi_min: float = 40.0
    rsi_max: float = 68.0
    vol_surge_min: float = 1.25
    require_above_ema200: bool = True
    require_green_candle: bool = True
    stop_atr_mult: float = 2.0
    rr_target: float = 3.0
    max_hold_bars: int = 20


@app.get("/api/test5k")
def api_get_test5k() -> Dict[str, Any]:
    return test5k_agent.get_dashboard_payload()


@app.post("/api/test5k/run")
def api_run_test5k() -> Dict[str, Any]:
    try:
        return test5k_agent.run_demo_cycle(sync_first=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/test5k/sync")
def api_sync_test5k() -> Dict[str, Any]:
    try:
        test5k_agent.sync_open_positions()
        return test5k_agent.get_dashboard_payload()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/test5k/execute")
def api_execute_test5k(req: Test5KExecuteRequest) -> Dict[str, Any]:
    try:
        trade = test5k_agent.execute_symbol_demo(
            symbol=req.symbol,
            strategy_override=req.strategy_name,
            entry_mode=req.entry_mode,
        )
        return {"trade": trade, "dashboard": test5k_agent.get_dashboard_payload()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/test5k/trades/{trade_id}/close")
def api_close_test5k_trade(trade_id: int) -> Dict[str, Any]:
    try:
        updated = test5k_agent.close_manual(trade_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="Trade not found")
    return {
        "trade": updated,
        "dashboard": test5k_agent.get_dashboard_payload(),
        "journal": test5k_agent.get_joint_journal_payload(),
    }


class JointJournalTradeRequest(BaseModel):
    symbol: str
    strategy_name: str = "Pre-Earnings Strategy"
    side: str = "LONG"
    setup_tag: Optional[str] = None
    execution_grade: Optional[str] = None
    emotion_tag: Optional[str] = None
    entry_price: float
    stop_loss: float
    take_profit: Optional[float] = None
    shares: float = 1.0
    fees: float = 0.0
    status: str = "OPEN"
    exit_price: Optional[float] = None
    notes: Optional[str] = None
    lessons: Optional[str] = None
    opened_at: Optional[str] = None


class JointJournalUpdateRequest(BaseModel):
    ticker: Optional[str] = None
    strategy_name: Optional[str] = None
    side: Optional[str] = None
    setup_tag: Optional[str] = None
    execution_grade: Optional[str] = None
    emotion_tag: Optional[str] = None
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    take_profit: Optional[float] = None
    shares: Optional[float] = None
    fees: Optional[float] = None
    status: Optional[str] = None
    exit_price: Optional[float] = None
    notes: Optional[str] = None
    lessons: Optional[str] = None
    why_taken: Optional[str] = None
    opened_at: Optional[str] = None
    closed_at: Optional[str] = None


@app.get("/api/joint-journal")
def api_get_joint_journal() -> Dict[str, Any]:
    return test5k_agent.get_joint_journal_payload()


@app.post("/api/joint-journal/sync")
def api_sync_joint_journal() -> Dict[str, Any]:
    test5k_agent.sync_open_positions()
    return test5k_agent.get_joint_journal_payload()


@app.post("/api/joint-journal/trades")
def api_add_joint_journal_trade(req: JointJournalTradeRequest) -> Dict[str, Any]:
    try:
        created = test5k_agent.add_user_journal_trade(
            symbol=req.symbol,
            strategy_name=req.strategy_name,
            entry_price=req.entry_price,
            stop_loss=req.stop_loss,
            take_profit=req.take_profit,
            shares=req.shares,
            status=req.status,
            exit_price=req.exit_price,
            notes=req.notes,
            side=req.side,
            setup_tag=req.setup_tag,
            execution_grade=req.execution_grade,
            emotion_tag=req.emotion_tag,
            fees=req.fees,
            lessons=req.lessons,
            opened_at=req.opened_at,
        )
        return {"trade": created, "journal": test5k_agent.get_joint_journal_payload()}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.patch("/api/joint-journal/trades/{trade_id}")
def api_update_joint_journal_trade(trade_id: int, req: JointJournalUpdateRequest) -> Dict[str, Any]:
    try:
        updates = req.model_dump(exclude_unset=True)
        updated = update_joint_journal_trade(trade_id, updates)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not updated:
        raise HTTPException(status_code=404, detail="Journal trade not found")
    enriched = test5k_agent._enrich_t1_fields([updated])[0]
    return {
        "trade": enriched,
        "journal": test5k_agent.get_joint_journal_payload(),
        "dashboard": test5k_agent.get_dashboard_payload(),
    }


@app.delete("/api/joint-journal/trades/{trade_id}")
def api_delete_joint_journal_trade(trade_id: int) -> Dict[str, Any]:
    deleted = delete_user_journal_trade(trade_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="User journal trade not found")
    return {"deleted": True, "journal": test5k_agent.get_joint_journal_payload()}


@app.patch("/api/test5k/settings")
def api_update_test5k_settings(req: Test5KSettingsRequest) -> Dict[str, Any]:
    update_test5k_account(
        auto_enabled=req.auto_enabled,
        max_positions=req.max_positions,
        risk_pct_per_trade=req.risk_pct_per_trade,
        exit_profile=req.exit_profile,
    )
    return test5k_agent.get_dashboard_payload()


@app.post("/api/test5k/reset")
def api_reset_test5k() -> Dict[str, Any]:
    reset_test5k_account(starting_balance=18000.0, max_positions=18)
    return test5k_agent.get_dashboard_payload()


@app.get("/api/test5k/export/csv")
def api_export_test5k_csv() -> StreamingResponse:
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID", "Trader", "Side", "Ticker", "Company", "Strategy Name", "Setup Tag",
        "Execution Grade", "Psychology", "Strategy Detail", "Signal",
        "Composite Score", "Entry Price", "Stop Loss (-1R)", "Take Profit (+3R)",
        "Shares", "Fees ($)", "Allocated ($)", "Risk 1R ($)", "Target 3R ($)", "R:R",
        "Current/Exit Price", "Status", "Realized/Unrealized P&L ($)",
        "Return (%)", "R-Multiple", "Notes", "Post-Trade Lessons", "Why Taken (Explanation)", "Macro Context", "Opened At", "Closed At", "Exit Reason",
    ])
    for t in list_test5k_trades(limit=5000):
        pnl = t.get("realized_pnl") if t.get("status") != "OPEN" else t.get("unrealized_pnl")
        px = t.get("exit_price") if t.get("status") != "OPEN" else t.get("current_price")
        writer.writerow([
            t.get("id"), t.get("trader_role") or "AGENT", t.get("side") or "LONG", t.get("ticker"), t.get("company_name"),
            t.get("strategy_name"), t.get("setup_tag") or "", t.get("execution_grade") or "", t.get("emotion_tag") or "",
            t.get("strategy_detail"), t.get("action_signal"), t.get("composite_score"),
            t.get("entry_price"), t.get("stop_loss"), t.get("take_profit"),
            t.get("shares"), t.get("fees") or 0.0, t.get("allocated_capital"), t.get("risk_amount"),
            t.get("target_profit_amount"), t.get("rr_ratio"), px, t.get("status"),
            pnl, t.get("return_pct"), t.get("r_multiple"), t.get("notes"), t.get("lessons") or "",
            t.get("why_taken") or "", t.get("macro_context") or "",
            t.get("opened_at"), t.get("closed_at"), t.get("exit_reason"),
        ])
    output.seek(0)
    fname = f"test5k_strategy_trades_{ny_today().strftime('%Y-%m-%d')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@app.get("/api/history")
def api_get_history(
    status: Optional[str] = Query(default=None),
    ticker: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    only_taken: bool = Query(default=False),
    traded_filter: str = Query(default="ALL"),
    month: Optional[str] = Query(default=None),
    limit: int = Query(default=500, le=5000),
) -> Dict[str, Any]:
    raw_records = query_history(
        status=status,
        ticker=ticker,
        date_from=date_from,
        date_to=date_to,
        only_taken=False,
        limit=max(limit, 1500),
    )
    unfiltered_enriched = test5k_agent.enrich_history_with_trades(raw_records)
    enriched = unfiltered_enriched
    if month and month.upper() != "ALL":
        m_prefix = month.strip()[:7]
        enriched = [
            r for r in enriched
            if str(r.get("earnings_date") or "").startswith(m_prefix) or str(r.get("scan_date") or "").startswith(m_prefix)
        ]
    tf = (traded_filter or "ALL").upper()
    if only_taken or tf == "TRADED":
        enriched = [r for r in enriched if r.get("was_traded")]
    elif tf == "NOT_TRADED":
        enriched = [r for r in enriched if not r.get("was_traded")]
    runs = get_scan_runs(limit=20)
    return {
        "records": enriched[:limit],
        "runs": runs,
        "monthly_report": test5k_agent.build_monthly_strategy_report(month=month, history_records=unfiltered_enriched),
    }


@app.get("/api/history/monthly-report")
def api_get_monthly_report(month: Optional[str] = Query(default=None)) -> Dict[str, Any]:
    return test5k_agent.build_monthly_strategy_report(month=month)


@app.get("/api/history/monthly-report/export")
def api_export_monthly_report(month: Optional[str] = Query(default=None)) -> StreamingResponse:
    rep = test5k_agent.build_monthly_strategy_report(month=month)
    raw = query_history(limit=5000)
    enriched = test5k_agent.enrich_history_with_trades(raw)
    sel = rep.get("selected_month") or "ALL"
    if sel != "ALL":
        enriched = [
            r for r in enriched
            if str(r.get("earnings_date") or "").startswith(sel) or str(r.get("scan_date") or "").startswith(sel)
        ]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["MONTHLY STRATEGY PERFORMANCE REPORT", f"Period: {sel}"])
    writer.writerow(["Strategy Name", "Trades", "Wins", "Losses", "Win Rate %", "Total P&L ($)", "ROI on Capital %", "Profit Factor", "Best Stock", "Verdict"])
    for s in rep.get("strategy_leaderboard", []):
        writer.writerow([
            s.get("strategy_name"), s.get("trades_count"), s.get("wins"), s.get("losses"),
            s.get("win_rate_pct") if s.get("win_rate_pct") is not None else "Pending",
            s.get("total_pnl"), s.get("return_on_allocated_pct"),
            s.get("profit_factor") if s.get("profit_factor") is not None else "—",
            f"{s.get('best_ticker')} (${s.get('best_ticker_pnl')})", s.get("verdict"),
        ])
    writer.writerow([])
    writer.writerow(["TRADED VS NOT TRADED SCANNER HISTORY ARCHIVE"])
    writer.writerow(["Scan Date", "Earnings Date", "Timing", "Ticker", "Scanner Status", "Score", "Traded Status", "Traded By", "Bot/User P&L ($)", "Pre-Earn %", "Post-1D %", "Reason / Notes"])
    for r in enriched:
        writer.writerow([
            r.get("scan_date"), r.get("earnings_date"), r.get("report_timing"), r.get("ticker"),
            r.get("strategy_status"), r.get("strategy_score"),
            "TRADED" if r.get("was_traded") else "NOT TRADED",
            ", ".join(r.get("traded_by") or []),
            r.get("trade_pnl_usd") if r.get("trade_pnl_usd") is not None else "",
            r.get("pre_earnings_return_pct") if r.get("pre_earnings_return_pct") is not None else "",
            r.get("post_1d_return_pct") if r.get("post_1d_return_pct") is not None else "",
            r.get("skip_reason") or "",
        ])
    output.seek(0)
    fname = f"earningsedge_monthly_report_{sel}_{ny_today().strftime('%Y%m%d')}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@app.post("/api/history/refresh-outcomes")
def api_refresh_outcomes(limit: int = 120) -> Dict[str, Any]:
    """Fetch post-scan and post-earnings returns for stored historical records."""
    res = main_agent.refresh_completed_outcomes(limit=limit)
    return {
        "checked": res["checked"],
        "updated": res["updated"],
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


@app.get("/api/research/summary")
def api_get_research_summary() -> Dict[str, Any]:
    settings = get_settings()
    evaluated = main_agent.get_evaluated_stocks(settings) if main_agent.raw_stocks else []
    return {
        **TWO_YEAR_RESEARCH_BENCHMARKS,
        "upcoming_financial_scorecard": build_live_financial_scorecard(evaluated),
    }


@app.post("/api/research/backtest")
def api_run_research_backtest(req: BacktestRequest) -> Dict[str, Any]:
    try:
        return run_custom_strategy_backtest(
            symbols=req.symbols,
            rsi_min=req.rsi_min,
            rsi_max=req.rsi_max,
            vol_surge_min=req.vol_surge_min,
            require_above_ema200=req.require_above_ema200,
            require_green_candle=req.require_green_candle,
            stop_atr_mult=req.stop_atr_mult,
            rr_target=req.rr_target,
            max_hold_bars=req.max_hold_bars,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Backtest error: {exc}")


@app.post("/api/alerts/test")
def api_test_push_alert() -> Dict[str, Any]:
    return send_push_alert(
        "EarningsEdge Test Alert",
        f"Telegram/Discord notification channel is active (NY Date: {ny_today().strftime('%Y-%m-%d')}).",
        force=True,
    )


@app.api_route("/api/cron/tick", methods=["GET", "POST"])
def api_cron_tick() -> Dict[str, Any]:
    """External keep-alive / cron endpoint to keep scanner & $10K Bot synchronized."""
    sync_res = test5k_agent.sync_open_positions()
    return {
        "status": "ok",
        "ny_today": ny_today().strftime("%Y-%m-%d"),
        "agent_state": main_agent.state,
        "test5k_sync": sync_res,
    }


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

    if source == "live" and main_agent.raw_stocks:
        settings = get_settings()
        rows = main_agent.get_evaluated_stocks(settings)
        today_str = ny_today().strftime("%Y-%m-%d")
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
                    today_str,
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
