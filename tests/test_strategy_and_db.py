"""Tests for indicator math, strategy evaluation, and SQLite history persistence."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend import database as db
from backend.bullish_patterns import analyze_bullish_dataframe, get_pattern_leaderboard
from backend.indicators import compute_all_indicators
from backend.market_data import is_us_trading_day, trading_days_between
from backend.strategy import evaluate_strategy


def test_indicators_and_strategy():
    dates = pd.bdate_range(end="2026-11-24", periods=260)
    rng = np.random.default_rng(42)
    returns = rng.normal(0.0008, 0.012, size=len(dates))
    close = 100.0 * np.cumprod(1.0 + returns)
    high = close * (1.0 + rng.uniform(0.003, 0.015, size=len(dates)))
    low = close * (1.0 - rng.uniform(0.003, 0.015, size=len(dates)))
    open_p = (high + low) / 2.0
    vol = rng.integers(1_000_000, 2_500_000, size=len(dates))
    vol[-1] = 3_200_000  # High relative volume

    df = pd.DataFrame(
        {"Open": open_p, "High": high, "Low": low, "Close": close, "Volume": vol},
        index=dates,
    )
    metrics = compute_all_indicators(df, past_earnings_dates=["2026-08-19", "2026-05-19"], rel_vol_threshold=1.0)
    assert metrics["price"] > 0
    assert metrics["ema_200"] is not None
    assert 0 <= metrics["rsi"] <= 100
    assert metrics["adx"] is not None
    assert metrics["dmi"] is not None
    assert metrics["rel_vol_label"] == "GOOD"
    assert 0 <= metrics["perf_others_score"] <= 6

    stock = {
        "ticker": "TEST",
        "earnings_date": "2026-11-26",
        "days_before_earnings": 1,
        "report_timing": "AMC",
        "inst_ownership": 75.0,
        "short_float": 2.5,
        "shares_float": 150.0,
        **metrics,
    }
    evaluated = evaluate_strategy(stock, db.DEFAULT_STRATEGY_SETTINGS)
    assert evaluated["strategy_status"] in ("PASS", "WATCHLIST", "FAIL")
    assert evaluated["strategy_max_score"] > 0
    assert "ignition_status" in evaluated


def test_ignition_volume_and_research_summary():
    import pandas as pd
    from backend.indicators import compute_pre_earnings_volume_surge
    from backend.research_summary import TWO_YEAR_RESEARCH_BENCHMARKS

    df = pd.DataFrame({
        "Open": [10.0, 10.1, 10.0, 10.0, 10.2, 10.6],
        "High": [10.2, 10.2, 10.1, 10.2, 10.7, 11.2],
        "Low": [9.9, 9.9, 9.8, 9.9, 10.1, 10.5],
        "Close": [10.1, 10.0, 9.95, 10.0, 10.6, 11.1],
        "Volume": [100000, 100000, 100000, 105000, 170000, 190000],
    })
    vs = compute_pre_earnings_volume_surge(df)
    assert vs["up_vol_surge"] is True
    assert vs["vol_2d_vs_prior3d"] >= 1.7

    ig_eval = evaluate_strategy({
        "ticker": "ANF",
        "price": 140.0,
        "rsi": 55.0,
        "adx": 22.0,
        "dmi": 8.0,
        "above_ema_200": True,
        "rel_vol_ratio": 2.0,
        "vol_2d_vs_prior3d": 1.6,
        "up_vol_surge": True,
        "short_float": 20.0,  # Above 15% cap, still qualifies as IGNITION!
        "fin_score": 78.0,
        "beat_rate_pct": 75.0,
        "revenue_growth": 11.2,
    }, db.DEFAULT_STRATEGY_SETTINGS)
    assert ig_eval["ignition_status"] == "IGNITION"
    assert len(TWO_YEAR_RESEARCH_BENCHMARKS["backtest_table"]) >= 6


def test_sqlite_history_and_analytics(tmp_path):
    orig_db = db.DB_PATH
    orig_dir = db.DATA_DIR
    db.DATA_DIR = tmp_path
    db.DB_PATH = tmp_path / "test.db"
    try:
        db.init_db()
        rec = {
            "earnings_date": "2026-11-26",
            "days_before_earnings": 1,
            "report_timing": "BMO",
            "ticker": "PANW",
            "company_name": "Palo Alto Networks",
            "exchange": "NASDAQ",
            "sector": "Technology",
            "price": 334.11,
            "perf_quarter": 5.47,
            "earnings_volatility": 15.08,
            "dmi": 3.0,
            "adx": 18.61,
            "rsi": 55.41,
            "rel_vol_ratio": 1.35,
            "rel_vol_label": "GOOD",
            "volatility_weekly": 2.09,
            "ema_200": 296.37,
            "above_ema_200": True,
            "shares_float": 319.97,
            "inst_ownership": 78.61,
            "short_float": 3.48,
            "perf_others_score": 5,
            "perf_others_total": 6,
            "strategy_score": 10,
            "strategy_max_score": 11,
            "strategy_status": "PASS",
            "passed_rules": ["Price Range", "RSI Zone"],
            "failed_rules": [],
        }
        run_id = db.save_scan_snapshot("2026-11-25", "2026-12-03", [rec], db.DEFAULT_STRATEGY_SETTINGS)
        assert run_id > 0
        rows = db.query_history()
        assert len(rows) == 1
        rec_id = rows[0]["id"]
        db.update_record_outcome(
            rec_id,
            {
                "pre_earnings_close": 345.0,
                "post_1d_close": 360.0,
                "post_5d_close": 365.0,
                "post_30d_close": 380.0,
                "latest_price": 380.0,
                "pre_earnings_return_pct": 3.26,
                "post_1d_return_pct": 7.75,
                "post_5d_return_pct": 9.25,
                "current_return_pct": 13.73,
            },
        )
        updated_journal = db.update_record_journal(rec_id, user_taken=True, user_entry_price=334.11, user_notes="Clean BMO setup")
        assert updated_journal["user_taken"] == 1
        analytics = db.compute_analytics()
        assert analytics["total_records"] == 1
        assert analytics["overall_pre_earnings"]["win_rate"] == 100.0
    finally:
        db.DB_PATH = orig_db
        db.DATA_DIR = orig_dir


def test_us_trading_calendar():
    from datetime import date
    # Thanksgiving 2026-11-26 is a holiday; Friday 2026-11-27 is trading day; Mon 2026-11-30 is 1 trading day after Fri
    assert is_us_trading_day(date(2026, 11, 26)) is False
    assert is_us_trading_day(date(2026, 11, 27)) is True
    assert trading_days_between(date(2026, 11, 25), date(2026, 11, 27)) == 1
    assert trading_days_between(date(2026, 11, 27), date(2026, 11, 30)) == 1


def test_bullish_patterns_and_leaderboard():
    lb = get_pattern_leaderboard()
    assert len(lb["patterns"]) == 67
    assert lb["summary"]["stocks_tested"] == 1000

    dates = pd.bdate_range(end="2026-11-27", periods=260)
    rng = np.random.default_rng(7)
    returns = rng.normal(0.001, 0.015, size=len(dates))
    close = 120.0 * np.cumprod(1.0 + returns)
    # Engineer a clean 20-day breakout on the final bar
    close[-1] = np.max(close[-25:-1]) * 1.03
    open_p = close * 0.99
    high = np.maximum(open_p, close) * 1.005
    low = np.minimum(open_p, close) * 0.995
    vol = rng.integers(1_000_000, 2_000_000, size=len(dates))
    vol[-1] = 4_500_000

    df = pd.DataFrame({"Open": open_p, "High": high, "Low": low, "Close": close, "Volume": vol}, index=dates)
    res = analyze_bullish_dataframe(df, lookback_days=5, symbol="TEST")
    assert "error" not in res
    assert res["active_count"] >= 1
    assert res["confluence_score"] > 0
    assert res["trade_plan"]["stop_loss"] < res["trade_plan"]["entry_ref"]
    assert res["trade_plan"]["target_2"] > res["trade_plan"]["entry_ref"]
    assert len(res["candles"]) == 180
    assert res["timeframe"] == "1d"
    assert isinstance(res["candles"][0]["time"], str)

    # Multi-timeframe intraday support (epoch ints for LightweightCharts)
    intraday_idx = pd.date_range("2026-11-15 09:30", periods=100, freq="1h", tz="America/New_York")
    df_intra = pd.DataFrame({
        "Open": open_p[-100:],
        "High": high[-100:],
        "Low": low[-100:],
        "Close": close[-100:],
        "Volume": vol[-100:],
    }, index=intraday_idx)
    res_1h = analyze_bullish_dataframe(df_intra, lookback_days=5, symbol="TEST", timeframe="1h")
    assert res_1h["timeframe"] == "1h"
    assert res_1h["intraday"] is True
    assert isinstance(res_1h["candles"][0]["time"], int)


def test_recommendation_agent_3to1():
    from backend.recommendation_agent import _build_3to1_plan

    plan = _build_3to1_plan(
        entry_price=150.0,
        atr14=3.2,
        swing_low_10=144.8,
        swing_low_20=140.5,
        ema20=146.2,
        sma50=138.0,
        blended_fv=190.0,
        entry_type="Market / Trigger Entry",
    )
    assert plan["entry"] == 150.0
    assert plan["stop_loss"] < plan["entry"]
    assert plan["take_profit"] > plan["entry"]
    risk = round(plan["entry"] - plan["stop_loss"], 2)
    reward = round(plan["take_profit"] - plan["entry"], 2)
    assert abs((reward / risk) - 3.0) < 0.02
    assert plan["rr_ratio"] == 3.0
    assert plan["breakeven_1r"] == round(plan["entry"] + risk, 2)
    assert plan["scale_2r"] == round(plan["entry"] + 2.0 * risk, 2)
    assert "Supported:" in (plan["fv_alignment"] or "")


def test_test5k_agent_and_db(tmp_dir: Path):
    import os
    from backend.test5k_agent import _size_3to1_position, Test5KAgent

    orig_db, orig_dir, orig_url = db.DB_PATH, db.DATA_DIR, os.environ.get("DATABASE_URL")
    try:
        os.environ.pop("DATABASE_URL", None)
        db.DATA_DIR = tmp_dir
        db.DB_PATH = tmp_dir / "test5k.db"
        db.init_db()
        # Simulate an older $5,000 account upgrading automatically to $18,000 (+8K equal-sleeve upgrade)
        acc_old = db.reset_test5k_account(5000.0)
        assert acc_old["cash_balance"] == 5000.0
        db.init_db()
        acc = db.get_test5k_account()
        assert acc["starting_balance"] == 18000.0
        assert acc["cash_balance"] == 18000.0
        assert acc["max_positions"] == 18

        sized = _size_3to1_position(
            entry=100.0,
            stop_loss=95.0,
            take_profit=115.0,
            cash_balance=10000.0,
            equity=10000.0,
            risk_pct_per_trade=1.0,
            max_positions=10,
        )
        assert sized is not None
        assert sized["rr_ratio"] == 3.0
        assert sized["take_profit"] == 115.0
        assert 850.0 <= sized["allocated_capital"] <= 1025.0  # 10-slot $1,000 split

        t1 = db.insert_test5k_trade({
            "ticker": "AAPL",
            "company_name": "Apple Inc.",
            "strategy_name": "Bullish Ideas Lab",
            "strategy_detail": "Ind: Parabolic SAR Flip",
            "action_signal": "BUY",
            "composite_score": 68.0,
            "entry_price": 100.0,
            "stop_loss": 95.0,
            "take_profit": 115.0,
            "shares": sized["shares"],
            "allocated_capital": sized["allocated_capital"],
            "risk_amount": sized["risk_amount"],
            "target_profit_amount": sized["target_profit_amount"],
            "rr_ratio": 3.0,
        })
        assert t1["strategy_name"] == "Bullish Ideas Lab"
        closed = db.close_test5k_trade(t1["id"], exit_price=115.0, status="CLOSED_TP", exit_reason="Hit 3R TP")
        assert closed["r_multiple"] == 3.0
        assert closed["realized_pnl"] > 0

        agent = Test5KAgent()
        payload = agent.get_dashboard_payload()
        assert payload["account"]["equity"] > 10000.0
        assert payload["best_strategy"]["strategy_name"] == "Bullish Ideas Lab"
        assert payload["best_strategy"]["win_rate_pct"] == 100.0
        assert len(payload["monthly_growth"]) >= 1
        assert payload["monthly_growth"][-1]["growth_pct"] > 0.0

        # T+1 Rule verification: buy today -> cannot sell same day; unlocks next trading day
        from datetime import date
        from backend.test5k_agent import _t1_eligibility

        opened_d, earliest_d, same_day_ok = _t1_eligibility("2026-11-27T15:00:00Z", current_ny_date=date(2026, 11, 27))
        assert opened_d == date(2026, 11, 27)
        assert earliest_d == date(2026, 11, 30)  # Skips weekend to Monday T+1
        assert same_day_ok is False
        _, _, next_day_ok = _t1_eligibility("2026-11-27T15:00:00Z", current_ny_date=date(2026, 11, 30))
        assert next_day_ok is True

        # Same-day open trade must reject manual close under T+1
        t2 = db.insert_test5k_trade({
            "ticker": "NVDA",
            "company_name": "NVIDIA",
            "strategy_name": "Pre-Earnings Strategy",
            "strategy_detail": "PASS",
            "action_signal": "BUY",
            "composite_score": 72.0,
            "entry_price": 150.0,
            "stop_loss": 140.0,
            "take_profit": 180.0,
            "shares": 5.0,
            "allocated_capital": 750.0,
            "risk_amount": 50.0,
            "target_profit_amount": 150.0,
            "rr_ratio": 3.0,
        })
        blocked = False
        try:
            agent.close_manual(t2["id"])
        except ValueError as err:
            blocked = "T+1 Rule" in str(err)
        assert blocked is True

        # Joint Journal: user trade must not drain Test5KAgent cash & produces separate chart series
        cash_before = db.get_test5k_account()["cash_balance"]
        u_trade = agent.add_user_journal_trade(
            symbol="MSFT",
            strategy_name="Bullish Ideas Lab",
            entry_price=400.0,
            stop_loss=380.0,
            take_profit=None,  # Auto 3:1 -> 460.0
            shares=2.0,
            status="CLOSED",
            exit_price=460.0,
            notes="3:1 user trade test",
        )
        assert u_trade["trader_role"] == "USER"
        assert u_trade["take_profit"] == 460.0
        assert u_trade["r_multiple"] == 3.0
        assert db.get_test5k_account()["cash_balance"] == cash_before

        jj = agent.get_joint_journal_payload()
        assert jj["user"]["trades_count"] == 1
        assert jj["user"]["realized_pnl"] == 120.0
        assert len(jj["user"]["series"]) == 2
        assert jj["agent"]["trades_count"] == 2
        assert len(jj["agent"]["series"]) == 3
        assert db.delete_user_journal_trade(t2["id"]) is False  # Agent trade protected
        assert db.delete_user_journal_trade(u_trade["id"]) is True

        # Pro Joint Journal: SHORT side + fees + Edit + Agent annotation + Pro KPIs
        u_short = agent.add_user_journal_trade(
            symbol="TSLA",
            strategy_name="My Discretionary Setup",
            side="SHORT",
            setup_tag="Gap & Go",
            execution_grade="A+",
            emotion_tag="Calm / Planned",
            entry_price=100.0,
            stop_loss=105.0,
            take_profit=None,  # Auto 3:1 SHORT -> 85.0
            shares=10.0,
            fees=4.0,
            status="CLOSED",
            exit_price=85.0,
            notes="Short breakdown below VWAP",
            lessons="Waited for retest",
        )
        assert u_short["side"] == "SHORT"
        assert u_short["take_profit"] == 85.0
        assert u_short["realized_pnl"] == 146.0  # (100 - 85) * 10 - 4 fees
        assert u_short["r_multiple"] == 3.0

        # Edit USER trade via PATCH logic
        u_edited = db.update_joint_journal_trade(
            u_short["id"],
            {
                "shares": 20.0,
                "fees": 6.0,
                "status": "CLOSED_MANUAL",
                "exit_price": 95.0,
                "execution_grade": "B",
                "lessons": "Covered early ahead of support",
            },
        )
        assert u_edited["realized_pnl"] == 94.0  # (100 - 95) * 20 - 6 fees
        assert u_edited["execution_grade"] == "B"
        assert u_edited["lessons"] == "Covered early ahead of support"

        # Annotate AGENT trade without mutating its numeric execution
        a_reviewed = db.update_joint_journal_trade(
            t2["id"],
            {
                "entry_price": 999.0,  # Should be ignored on AGENT trade
                "execution_grade": "A",
                "emotion_tag": "Disciplined",
                "setup_tag": "Earnings Momentum",
                "lessons": "Clean T+1 entry",
            },
        )
        assert a_reviewed["entry_price"] == 150.0
        assert a_reviewed["execution_grade"] == "A"
        assert a_reviewed["setup_tag"] == "Earnings Momentum"

        # Add a losing user trade so Expectancy, Profit Factor & Max Drawdown verify cleanly
        u_loss = agent.add_user_journal_trade(
            symbol="AMD",
            strategy_name="Bullish Ideas Lab",
            side="LONG",
            setup_tag="Breakout",
            execution_grade="C",
            emotion_tag="FOMO",
            entry_price=100.0,
            stop_loss=95.0,
            shares=10.0,
            fees=0.0,
            status="CLOSED",
            exit_price=95.0,
            notes="Chased breakout",
        )
        assert u_loss["realized_pnl"] == -50.0

        pro_jj = agent.get_joint_journal_payload()
        assert pro_jj["user"]["profit_factor"] == 1.88  # 94 / 50
        assert pro_jj["user"]["expectancy_usd"] == 22.0  # (94 - 50) / 2
        assert pro_jj["user"]["max_drawdown_usd"] == 50.0
        assert len(pro_jj["user"]["grade_breakdown"]) >= 2
        assert len(pro_jj["user"]["emotion_breakdown"]) >= 2
        assert len(pro_jj["user"]["setup_breakdown"]) >= 2
        assert db.delete_user_journal_trade(u_short["id"]) is True
        assert db.delete_user_journal_trade(u_loss["id"]) is True

        # Market-hours awareness test
        from datetime import datetime
        from backend.market_data import NY_TZ
        from backend.test5k_agent import _market_open_info

        pre_open = _market_open_info(datetime(2026, 12, 2, 3, 36, tzinfo=NY_TZ))
        assert pre_open["is_open"] is False
        assert pre_open["session"] == "OVERNIGHT"
        assert pre_open["next_open"] == "2026-12-02 09:30 EST"

        during_open = _market_open_info(datetime(2026, 12, 2, 10, 15, tzinfo=NY_TZ))
        assert during_open["is_open"] is True
        assert during_open["session"] == "MARKET OPEN"

        after_hours = _market_open_info(datetime(2026, 12, 2, 16, 5, tzinfo=NY_TZ))
        assert after_hours["is_open"] is False
        assert after_hours["next_open"] == "2026-12-03 09:30 EST"

        # Strict One-Stock-Per-Company Normalization + Macro News + 3rd Journal Diagram (SUGGESTED)
        from backend.recommendation_agent import normalize_company_key, recommendation_agent
        from backend.macro_news import score_stock_macro_fit

        assert normalize_company_key("GOOG", "Alphabet Inc.") == normalize_company_key("GOOGL", "Alphabet Inc. Class A")
        assert normalize_company_key("AAPL", "Apple Inc.") == "apple"

        # Bot cannot execute a second trade on a company it already traded (AAPL was t1)
        orig_analyze = recommendation_agent.analyze_symbol
        recommendation_agent.analyze_symbol = lambda sym, entry_mode="market", **kw: {
            "symbol": sym,
            "name": "Apple Inc.",
            "company_key": "apple",
            "live_price": 220.0,
            "action": "BUY",
            "composite_score": 74.0,
            "aligned_count": 2,
            "total_engines": 3,
            "aligned_engines": ["Bullish Lab", "ACF 10-K"],
            "market_plan": {"entry": 220.0, "stop_loss": 210.0, "take_profit": 250.0},
            "strategies": {"bullish": {"bullish": True, "score_pct": 75.0}},
            "why_taken": "Mocked explanation",
            "macro": {"summary": "S&P 500 constructive"},
        }
        try:
            dup_blocked = False
            try:
                agent.execute_symbol_demo("AAPL")
            except ValueError as err:
                dup_blocked = "One-Stock-Per-Company Rule" in str(err)
            assert dup_blocked is True
        finally:
            recommendation_agent.analyze_symbol = orig_analyze

        # Suggesting Agent Macro Long 3rd Cohort + Why Taken Persistence
        mock_macro = {
            "regime": "Risk-On Bullish",
            "macro_score": 72.0,
            "plain_summary": "S&P 500 gained +1.2% above moving averages with calm VIX.",
            "spx": {"price": 6050.0, "change_5d_pct": 1.2},
            "treasury_10y": {"yield_pct": 4.2, "change_5d_bps": -5.0},
            "vix": {"level": 14.0, "mood": "Calm"},
            "headlines": [],
        }
        fit = score_stock_macro_fit(
            symbol="MSFT",
            sector="Technology",
            above_sma200=True,
            perf_quarter=12.0,
            upside_pct=18.0,
            nd_ebitda=0.3,
            macro_env=mock_macro,
        )
        assert fit["macro_fit_score"] >= 70.0
        assert "MSFT" in fit["summary"]

        s_trade = db.insert_test5k_trade({
            "ticker": "MSFT",
            "company_name": "Microsoft Corporation",
            "strategy_name": "Macro Long Suggestion",
            "strategy_detail": "SPX500 (Risk-On Bullish) · Score 82/100",
            "action_signal": "LONG_SUGGEST",
            "composite_score": 82.0,
            "entry_price": 420.0,
            "stop_loss": 400.0,
            "take_profit": 480.0,
            "shares": 2.38,
            "allocated_capital": 999.6,
            "risk_amount": 47.6,
            "target_profit_amount": 142.8,
            "rr_ratio": 3.0,
            "trader_role": "SUGGESTED",
            "side": "LONG",
            "why_taken": "Macro & S&P 500 uptrend aligns with 18% ACF 10-K Fair Value upside.",
            "macro_context": mock_macro["plain_summary"],
        })
        jj3 = agent.get_joint_journal_payload()
        assert jj3["suggested"]["trades_count"] == 1
        assert len(jj3["suggested"]["series"]) == 2
        sug_row = next(t for t in jj3["trades"] if t["id"] == s_trade["id"])
        assert "Macro & S&P 500 uptrend" in sug_row["why_taken"]
        assert db.delete_user_journal_trade(s_trade["id"]) is True
    finally:
        db.DB_PATH = orig_db
        db.DATA_DIR = orig_dir
        if orig_url is not None:
            os.environ["DATABASE_URL"] = orig_url


def test_terminal_chart_module() -> None:
    from unittest.mock import patch
    import numpy as np
    import pandas as pd
    from backend.main import app as fastapi_app
    from backend import terminal_chart as tc

    routes = [getattr(r, "path", "") for r in fastapi_app.routes]
    assert "/api/terminal/chart" in routes

    idx = pd.date_range("2025-01-01", periods=120, freq="D")
    base = 100.0 + np.linspace(0.0, 25.0, 120) + np.sin(np.arange(120) * 0.3) * 2.0
    df = pd.DataFrame({
        "Open": base - 0.5,
        "High": base + 1.5,
        "Low": base - 1.5,
        "Close": base + 0.4,
        "Volume": np.full(120, 2_500_000.0),
    }, index=idx)

    st, st_dir = tc._compute_supertrend(df)
    psar = tc._compute_parabolic_sar(df)
    assert len(st) == 120 and len(st_dir) == 120
    assert psar.notna().sum() == 120

    class FakeTicker:
        def __init__(self, sym):
            self.sym = sym
            self.news = [{"title": "NVDA posts record AI revenue", "publisher": "Reuters", "link": "https://example.com/1"}]

        def history(self, period="2y", interval="1d", prepost=False, auto_adjust=True):
            return df.copy()

        def get_earnings_dates(self, limit=12):
            ed_idx = pd.to_datetime(["2025-03-01", "2025-05-20"])
            return pd.DataFrame(
                {
                    "Reported EPS": [1.10, None],
                    "EPS Estimate": [0.95, 1.05],
                    "Surprise(%)": [15.8, None],
                },
                index=ed_idx,
            )

    fake_enrich = {
        "company_name": "NVIDIA Corporation",
        "exchange": "NASDAQ",
        "price": 125.4,
        "fin_score": 82,
        "fin_opinion": "Strong Balance Sheet & Growth",
        "past_earnings": [{"date": "2025-03-01", "eps_actual": 1.1, "eps_est": 0.95, "surprise_pct": 15.8}],
        "next_earnings_date": "2025-05-20",
    }

    with patch.object(tc.yf, "Ticker", FakeTicker), patch.object(tc, "enrich_ticker", return_value=fake_enrich):
        payload = tc.build_terminal_chart_payload("NVDA", "1d")

    assert payload["symbol"] == "NVDA"
    assert len(payload["candles"]) == 120
    assert len(payload["volume"]) == 120
    assert "ema20" in payload["overlays"] and len(payload["overlays"]["ema20"]) > 50
    assert "supertrend" in payload["overlays"]
    assert "psar" in payload["overlays"]
    assert "ichimoku_tenkan" in payload["overlays"]
    assert "rsi14" in payload["oscillators"]
    assert "macd_line" in payload["oscillators"]
    assert "stoch_k" in payload["oscillators"]
    assert "adx14" in payload["oscillators"]
    sugg = payload["suggested_3to1"]
    assert sugg["stop_loss"] < sugg["entry"] < sugg["take_profit"]
    assert round((sugg["take_profit"] - sugg["entry"]) / (sugg["entry"] - sugg["stop_loss"]), 1) == 3.0
    assert payload["financials"]["fin_score"] == 82
    assert len(payload["news"]) >= 1
    assert any("Beat" in m.get("text", "") or "E" in m.get("text", "") for m in payload["markers"])
    assert "3m" in tc._TF_CONFIG and "30m" in tc._TF_CONFIG and "2h" in tc._TF_CONFIG


def test_monthly_report_mfe_alerts_and_backtester(tmp_path: Path) -> None:
    import os
    from unittest.mock import patch
    import numpy as np
    import pandas as pd
    from backend import database as db
    from backend import backtester, alerts
    from backend.main import app as fastapi_app
    from backend.test5k_agent import Test5KAgent

    routes = [getattr(r, "path", "") for r in fastapi_app.routes]
    for expected in [
        "/api/history/monthly-report",
        "/api/history/monthly-report/export",
        "/api/research/backtest",
        "/api/alerts/test",
        "/api/cron/tick",
    ]:
        assert expected in routes, f"Missing route {expected}"

    # Verify Backtester on synthetic trend-up OHLCV bars
    idx = pd.date_range("2024-01-01", periods=300, freq="D")
    base = 100.0 + np.linspace(0.0, 55.0, 300) + np.sin(np.arange(300) * 0.25) * 1.5
    vols = np.full(300, 1_000_000.0)
    vols[220:225] = 2_200_000.0
    fake_df = pd.DataFrame({
        "Open": base - 0.5,
        "High": base + 1.8,
        "Low": base - 0.8,
        "Close": base + 0.6,
        "Volume": vols,
    }, index=idx)
    with patch.object(backtester.yf, "download", return_value=fake_df):
        bt = backtester.run_custom_strategy_backtest(symbols=["NVDA"], rsi_min=20.0, rsi_max=85.0, vol_surge_min=1.0, rr_target=2.0)
    assert "summary" in bt and "equity_curve" in bt
    assert bt["summary"]["trades_count"] >= 1

    # Verify Alerts fallback safely when unconfigured
    res_alert = alerts.send_push_alert("Test", "Body", force=False)
    assert "sent" in res_alert

    # Verify History Traded vs Untraded + Monthly Report + Exit Profile + MFE/MAE
    orig_db = db.DB_PATH
    orig_dir = db.DATA_DIR
    orig_url = os.environ.pop("DATABASE_URL", None)
    try:
        db.DATA_DIR = tmp_path
        db.DB_PATH = tmp_path / "monthly_report_test.db"
        db.init_db()

        acc_upd = db.update_test5k_account(exit_profile="TRAILING_2R")
        assert acc_upd["exit_profile"] == "TRAILING_2R"

        # Save 2 PASS scan records: AAPL (will trade) and MSFT (will NOT trade)
        from backend.strategy import evaluate_strategy
        rec_aapl = evaluate_strategy({"ticker": "AAPL", "earnings_date": "2026-12-23", "report_timing": "AMC", "price": 200.0, "perf_quarter": 15.0, "earnings_volatility": 5.0, "dmi": 5.0, "adx": 22.0, "rsi": 50.0, "rel_vol_ratio": 1.2, "rel_vol_label": "GOOD", "volatility_weekly": 4.0, "ema_200": 180.0, "inst_ownership": 60.0, "short_float": 2.0, "perf_others": {"day": 1, "week": 1, "month": 1, "qtr": 1, "half": 1, "year": 1}}, db.get_settings())
        rec_msft = evaluate_strategy({"ticker": "MSFT", "earnings_date": "2026-12-24", "report_timing": "BMO", "price": 400.0, "perf_quarter": 12.0, "earnings_volatility": 4.5, "dmi": 4.0, "adx": 24.0, "rsi": 52.0, "rel_vol_ratio": 1.1, "rel_vol_label": "GOOD", "volatility_weekly": 3.5, "ema_200": 370.0, "inst_ownership": 70.0, "short_float": 1.5, "perf_others": {"day": 1, "week": 1, "month": 1, "qtr": 1, "half": 1, "year": 1}}, db.get_settings())
        db.save_scan_snapshot("2026-12-22", "2026-12-24", [rec_aapl, rec_msft], db.get_settings())

        tr = db.insert_test5k_trade({
            "ticker": "AAPL",
            "company_name": "Apple Inc.",
            "strategy_name": "Pre-Earnings Strategy",
            "entry_price": 200.0,
            "stop_loss": 190.0,
            "take_profit": 230.0,
            "shares": 5.0,
            "allocated_capital": 1000.0,
            "risk_amount": 50.0,
            "target_profit_amount": 150.0,
            "trader_role": "AGENT",
            "side": "LONG",
        })
        db.update_open_test5k_mark_to_market(tr["id"], 216.0, highest_price=216.0, lowest_price=198.0, mfe_r=1.6, mae_r=0.2, new_stop_loss=200.0, breakeven_armed=1)
        db.close_test5k_trade(tr["id"], exit_price=230.0, status="CLOSED_TP", exit_reason="Hit +3R TP")

        agent = Test5KAgent()
        enriched = agent.enrich_history_with_trades(db.query_history(limit=100))
        by_sym = {r["ticker"]: r for r in enriched}
        assert by_sym["AAPL"]["was_traded"] is True
        assert "$10K BOT" in by_sym["AAPL"]["traded_by"]
        assert by_sym["AAPL"]["trade_pnl_usd"] == 150.0
        assert by_sym["MSFT"]["was_traded"] is False
        assert "NOT TRADED" in by_sym["MSFT"]["traded_by"]

        rep = agent.build_monthly_strategy_report(month="ALL", history_records=enriched)
        assert rep["headline"]["top_strategy"] == "Pre-Earnings Strategy"
        assert rep["headline"]["top_strategy_pnl"] == 150.0
        assert rep["headline"]["traded_setups"] == 1
        assert rep["headline"]["untraded_pass_setups"] == 1
    finally:
        db.DB_PATH = orig_db
        db.DATA_DIR = orig_dir
        if orig_url is not None:
            os.environ["DATABASE_URL"] = orig_url


def test_18k_equal_3k_strategy_split(tmp_path: Path):
    """Verify $10K -> $18K (+$8K) upgrade preserves open trades and allocates new cash only into under-$3K sleeves."""
    import os
    from unittest.mock import patch
    from backend import database as db
    from backend.test5k_agent import Test5KAgent, STRATEGY_NAMES

    tmp_path.mkdir(parents=True, exist_ok=True)
    orig_db = db.DB_PATH
    orig_dir = db.DATA_DIR
    orig_url = os.environ.pop("DATABASE_URL", None)
    try:
        db.DATA_DIR = tmp_path
        db.DB_PATH = tmp_path / "split18k.db"
        db.init_db()

        # Simulate legacy $10K account with uneven open positions already active
        db.reset_test5k_account(10000.0, 10)
        t_over1 = db.insert_test5k_trade({
            "ticker": "NVDA", "company_name": "NVIDIA Corp", "strategy_name": "Pre-Earnings Strategy",
            "entry_price": 100.0, "stop_loss": 95.0, "take_profit": 115.0,
            "shares": 32.0, "allocated_capital": 3200.0, "risk_amount": 160.0, "target_profit_amount": 480.0,
        })
        t_over2 = db.insert_test5k_trade({
            "ticker": "MSFT", "company_name": "Microsoft Corp", "strategy_name": "Multi-Strategy Consensus",
            "entry_price": 400.0, "stop_loss": 380.0, "take_profit": 460.0,
            "shares": 9.0, "allocated_capital": 3600.0, "risk_amount": 180.0, "target_profit_amount": 540.0,
        })
        acc_before = db.get_test5k_account()
        assert acc_before["starting_balance"] == 10000.0
        assert acc_before["cash_balance"] == 3200.0

        # Upgrading DB adds +$8,000 cleanly without wiping open trades
        db.init_db()
        acc_after = db.get_test5k_account()
        assert acc_after["starting_balance"] == 18000.0
        assert acc_after["cash_balance"] == 11200.0
        assert acc_after["max_positions"] == 18
        open_now = db.list_test5k_trades(trader_role="AGENT", status="OPEN", limit=100)
        assert {t["ticker"] for t in open_now} == {"NVDA", "MSFT"}

        # Idempotent: calling init_db() again must NOT add another +$8K
        db.init_db()
        assert db.get_test5k_account()["cash_balance"] == 11200.0

        agent = Test5KAgent()
        # Mock market open & candidate pool across overfunded + underfunded strategies
        mock_cands = [
            ("Pre-Earnings Strategy", "PASS", {"symbol": "ORCL", "name": "Oracle", "live_price": 150.0, "composite_score": 88.0, "market_plan": {"stop_loss": 142.5, "take_profit": 172.5}}),
            ("ACF 10-K Valuation", "ACF", {"symbol": "GOOGL", "name": "Alphabet", "live_price": 180.0, "composite_score": 82.0, "market_plan": {"stop_loss": 171.0, "take_profit": 207.0}}),
            ("ACF 10-K Valuation", "ACF", {"symbol": "META", "name": "Meta Platforms", "live_price": 500.0, "composite_score": 80.0, "market_plan": {"stop_loss": 475.0, "take_profit": 575.0}}),
            ("Earnings Ignition (+20%)", "IGN", {"symbol": "PLTR", "name": "Palantir", "live_price": 60.0, "composite_score": 79.0, "market_plan": {"stop_loss": 57.0, "take_profit": 69.0}}),
            ("Macro Long Suggestion", "MACRO", {"symbol": "XOM", "name": "Exxon Mobil", "live_price": 110.0, "composite_score": 76.0, "market_plan": {"stop_loss": 104.5, "take_profit": 126.5}}),
            ("Bullish Ideas Lab", "BULL", {"symbol": "AVGO", "name": "Broadcom", "live_price": 170.0, "composite_score": 75.0, "market_plan": {"stop_loss": 161.5, "take_profit": 195.5}}),
        ]
        with patch("backend.test5k_agent._market_open_info", return_value={"is_open": True, "session": "OPEN", "ny_time": "10:30 EST", "next_open": "09:30 EST"}), \
             patch.object(agent, "_gather_candidates", return_value=mock_cands):
            payload = agent.run_demo_cycle(sync_first=False)

        assert payload["account"]["sleeve_target_usd"] == 3000.0
        by_strat = {s["strategy_name"]: s for s in payload["strategy_stats"]}
        assert set(by_strat.keys()) == set(STRATEGY_NAMES)
        # Over-funded Pre-Earnings ($3,200 >= $3,000) MUST NOT take ORCL
        new_syms = {t["ticker"] for t in payload["trades"]}
        assert "ORCL" not in new_syms
        assert by_strat["Pre-Earnings Strategy"]["allocated_capital"] == 3200.0
        # Under-funded sleeves received the new capital fairly (each <= $3,000 target)
        for sname in ("ACF 10-K Valuation", "Earnings Ignition (+20%)", "Macro Long Suggestion", "Bullish Ideas Lab"):
            assert by_strat[sname]["allocated_capital"] > 0.0
            assert by_strat[sname]["allocated_capital"] <= 3000.0
    finally:
        db.DB_PATH = orig_db
        db.DATA_DIR = orig_dir
        if orig_url is not None:
            os.environ["DATABASE_URL"] = orig_url


if __name__ == "__main__":
    import tempfile
    test_indicators_and_strategy()
    test_ignition_volume_and_research_summary()
    test_us_trading_calendar()
    test_bullish_patterns_and_leaderboard()
    test_recommendation_agent_3to1()
    test_terminal_chart_module()
    with tempfile.TemporaryDirectory() as td:
        test_sqlite_history_and_analytics(Path(td))
        test_test5k_agent_and_db(Path(td))
        test_monthly_report_mfe_alerts_and_backtester(Path(td) / "sub_rep")
        test_18k_equal_3k_strategy_split(Path(td) / "sub_18k")
    print("ALL TESTS PASSED")
