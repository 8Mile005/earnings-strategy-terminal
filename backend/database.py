"""Dual-backend persistence layer (PostgreSQL via DATABASE_URL for cloud, SQLite fallback for local)."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("EARNINGS_DATA_DIR", str(BASE_DIR / "data")))
DB_PATH = DATA_DIR / "earnings_history.db"
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

DEFAULT_STRATEGY_SETTINGS: Dict[str, Any] = {
    "preset_name": "Teacher's Base Strategy",
    "lookahead_days": 7,
    "min_price": 5.0,
    "max_price": 2000.0,
    "require_above_ema200": False,
    "rsi_min": 35.0,
    "rsi_max": 65.0,
    "adx_min": 12.0,
    "adx_max": 45.0,
    "dmi_min": -15.0,
    "dmi_max": 15.0,
    "rel_vol_good_threshold": 1.0,
    "require_good_rel_vol": False,
    "min_earnings_vol": 3.0,
    "max_weekly_vol": 10.0,
    "min_inst_ownership": 30.0,
    "max_short_float": 15.0,
    "min_perf_others": 3,
    "exchanges": ["NYSE", "NASDAQ", "AMEX"],
    "auto_save_history": True,
}


def is_postgres() -> bool:
    return bool(os.environ.get("DATABASE_URL", "").strip())


def db_backend_label() -> str:
    return "PostgreSQL" if is_postgres() else "SQLite"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _adapt_sql(sql: str) -> str:
    if is_postgres():
        return sql.replace("?", "%s")
    return sql


@contextmanager
def get_conn():
    db_url = os.environ.get("DATABASE_URL", "").strip()
    if db_url:
        import psycopg
        from psycopg.rows import dict_row

        # Normalize postgres:// to postgresql:// if provided by older platforms
        if db_url.startswith("postgres://"):
            db_url = "postgresql://" + db_url[len("postgres://"):]
        conn = psycopg.connect(db_url, row_factory=dict_row)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def _exec(conn, sql: str, params: Tuple[Any, ...] = ()):
    cur = conn.cursor()
    cur.execute(_adapt_sql(sql), params)
    return cur


def init_db() -> None:
    """Create tables if they do not exist and seed default settings."""
    pk_def = "SERIAL PRIMARY KEY" if is_postgres() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    float_t = "DOUBLE PRECISION" if is_postgres() else "REAL"

    with get_conn() as conn:
        _exec(
            conn,
            """
            CREATE TABLE IF NOT EXISTS strategy_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                settings_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        )
        _exec(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS scan_runs (
                id {pk_def},
                run_at TEXT NOT NULL,
                window_start TEXT NOT NULL,
                window_end TEXT NOT NULL,
                total_candidates INTEGER NOT NULL DEFAULT 0,
                passed_count INTEGER NOT NULL DEFAULT 0,
                watchlist_count INTEGER NOT NULL DEFAULT 0,
                settings_snapshot TEXT NOT NULL
            )
            """,
        )
        _exec(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS scan_records (
                id {pk_def},
                scan_run_id INTEGER REFERENCES scan_runs(id),
                scan_date TEXT NOT NULL,
                earnings_date TEXT NOT NULL,
                days_before_earnings INTEGER NOT NULL,
                report_timing TEXT NOT NULL,
                ticker TEXT NOT NULL,
                company_name TEXT,
                exchange TEXT,
                sector TEXT,
                price_at_scan {float_t},
                perf_quarter {float_t},
                earnings_volatility {float_t},
                dmi {float_t},
                adx {float_t},
                rsi {float_t},
                rel_vol_ratio {float_t},
                rel_vol_label TEXT,
                volatility_weekly {float_t},
                ema_200 {float_t},
                above_ema_200 INTEGER,
                shares_float {float_t},
                inst_ownership {float_t},
                short_float {float_t},
                perf_others_score INTEGER,
                perf_others_total INTEGER DEFAULT 6,
                strategy_score INTEGER,
                strategy_max_score INTEGER,
                strategy_status TEXT,
                passed_rules_json TEXT,
                failed_rules_json TEXT,
                market_cap {float_t},
                pe_ratio {float_t},
                revenue_growth {float_t},
                profit_margin {float_t},
                debt_to_equity {float_t},
                pre_earnings_close {float_t},
                post_1d_close {float_t},
                post_5d_close {float_t},
                post_30d_close {float_t},
                latest_price {float_t},
                pre_earnings_return_pct {float_t},
                post_1d_return_pct {float_t},
                post_5d_return_pct {float_t},
                current_return_pct {float_t},
                outcome_updated_at TEXT,
                user_taken INTEGER DEFAULT 0,
                user_entry_price {float_t},
                user_exit_price {float_t},
                user_notes TEXT,
                created_at TEXT NOT NULL,
                UNIQUE(scan_date, earnings_date, ticker)
            )
            """,
        )
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_records_earnings_date ON scan_records(earnings_date)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_records_ticker ON scan_records(ticker)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_records_status ON scan_records(strategy_status)")

        existing = _exec(conn, "SELECT id FROM strategy_settings WHERE id = 1").fetchone()
        if not existing:
            _exec(
                conn,
                "INSERT INTO strategy_settings (id, settings_json, updated_at) VALUES (1, ?, ?)",
                (json.dumps(DEFAULT_STRATEGY_SETTINGS), utc_now_iso()),
            )

        _exec(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS test5k_account (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                starting_balance {float_t} NOT NULL DEFAULT 5000.0,
                cash_balance {float_t} NOT NULL DEFAULT 5000.0,
                auto_enabled INTEGER NOT NULL DEFAULT 1,
                max_positions INTEGER NOT NULL DEFAULT 10,
                risk_pct_per_trade {float_t} NOT NULL DEFAULT 1.0,
                last_cycle_at TEXT,
                updated_at TEXT NOT NULL
            )
            """,
        )
        _exec(
            conn,
            f"""
            CREATE TABLE IF NOT EXISTS test5k_trades (
                id {pk_def},
                ticker TEXT NOT NULL,
                company_name TEXT,
                strategy_name TEXT NOT NULL,
                strategy_detail TEXT,
                action_signal TEXT,
                composite_score {float_t},
                entry_price {float_t} NOT NULL,
                stop_loss {float_t} NOT NULL,
                take_profit {float_t} NOT NULL,
                shares {float_t} NOT NULL,
                allocated_capital {float_t} NOT NULL,
                risk_amount {float_t} NOT NULL,
                target_profit_amount {float_t} NOT NULL,
                rr_ratio {float_t} NOT NULL DEFAULT 3.0,
                current_price {float_t},
                unrealized_pnl {float_t} DEFAULT 0.0,
                status TEXT NOT NULL DEFAULT 'OPEN',
                exit_price {float_t},
                realized_pnl {float_t},
                return_pct {float_t},
                r_multiple {float_t},
                exit_reason TEXT,
                trader_role TEXT NOT NULL DEFAULT 'AGENT',
                notes TEXT,
                opened_at TEXT NOT NULL,
                closed_at TEXT,
                last_checked_at TEXT
            )
            """,
        )
        # Safe online migration for existing PostgreSQL / SQLite deployments
        if is_postgres():
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS trader_role TEXT NOT NULL DEFAULT 'AGENT'")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS notes TEXT")
        else:
            cols = {r["name"] for r in _exec(conn, "PRAGMA table_info(test5k_trades)").fetchall()}
            if "trader_role" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN trader_role TEXT NOT NULL DEFAULT 'AGENT'")
            if "notes" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN notes TEXT")

        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_status ON test5k_trades(status)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_strategy ON test5k_trades(strategy_name)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_ticker ON test5k_trades(ticker)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_role ON test5k_trades(trader_role)")

        existing_t5k = _exec(conn, "SELECT id FROM test5k_account WHERE id = 1").fetchone()
        if not existing_t5k:
            _exec(
                conn,
                "INSERT INTO test5k_account (id, starting_balance, cash_balance, auto_enabled, max_positions, risk_pct_per_trade, updated_at) VALUES (1, 5000.0, 5000.0, 1, 10, 1.0, ?)",
                (utc_now_iso(),),
            )


def get_settings() -> Dict[str, Any]:
    with get_conn() as conn:
        row = _exec(conn, "SELECT settings_json FROM strategy_settings WHERE id = 1").fetchone()
        if not row:
            return dict(DEFAULT_STRATEGY_SETTINGS)
        saved = json.loads(row["settings_json"])
        merged = dict(DEFAULT_STRATEGY_SETTINGS)
        merged.update(saved)
        return merged


def save_settings(new_settings: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(DEFAULT_STRATEGY_SETTINGS)
    merged.update(new_settings)
    with get_conn() as conn:
        _exec(
            conn,
            """
            INSERT INTO strategy_settings (id, settings_json, updated_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET settings_json = excluded.settings_json, updated_at = excluded.updated_at
            """,
            (json.dumps(merged), utc_now_iso()),
        )
    return merged


def save_scan_snapshot(
    window_start: str,
    window_end: str,
    records: List[Dict[str, Any]],
    settings: Dict[str, Any],
    only_save_matching: bool = False,
    only_save_passed: bool = True,
) -> int:
    """Persist a scan run and upsert daily ticker snapshots into history."""
    now_iso = utc_now_iso()
    scan_date = datetime.now(NY_TZ).strftime("%Y-%m-%d")
    if only_save_passed:
        to_store = [r for r in records if r.get("strategy_status") == "PASS"]
    elif only_save_matching:
        to_store = [r for r in records if r.get("strategy_status") in ("PASS", "WATCHLIST")]
    else:
        to_store = records

    passed_count = sum(1 for r in records if r.get("strategy_status") == "PASS")
    watchlist_count = sum(1 for r in records if r.get("strategy_status") == "WATCHLIST")

    with get_conn() as conn:
        cur = _exec(
            conn,
            """
            INSERT INTO scan_runs (
                run_at, window_start, window_end, total_candidates,
                passed_count, watchlist_count, settings_snapshot
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                now_iso,
                window_start,
                window_end,
                len(records),
                passed_count,
                watchlist_count,
                json.dumps(settings),
            ),
        )
        run_row = cur.fetchone()
        run_id = int(run_row["id"])

        upsert_sql = _adapt_sql(
            """
            INSERT INTO scan_records (
                scan_run_id, scan_date, earnings_date, days_before_earnings,
                report_timing, ticker, company_name, exchange, sector,
                price_at_scan, perf_quarter, earnings_volatility, dmi, adx, rsi,
                rel_vol_ratio, rel_vol_label, volatility_weekly, ema_200, above_ema_200,
                shares_float, inst_ownership, short_float, perf_others_score, perf_others_total,
                strategy_score, strategy_max_score, strategy_status,
                passed_rules_json, failed_rules_json,
                market_cap, pe_ratio, revenue_growth, profit_margin, debt_to_equity,
                created_at
            ) VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?,
                ?, ?, ?, ?, ?,
                ?
            )
            ON CONFLICT(scan_date, earnings_date, ticker) DO UPDATE SET
                scan_run_id = excluded.scan_run_id,
                days_before_earnings = excluded.days_before_earnings,
                report_timing = excluded.report_timing,
                company_name = COALESCE(excluded.company_name, scan_records.company_name),
                exchange = COALESCE(excluded.exchange, scan_records.exchange),
                sector = COALESCE(excluded.sector, scan_records.sector),
                price_at_scan = excluded.price_at_scan,
                perf_quarter = excluded.perf_quarter,
                earnings_volatility = excluded.earnings_volatility,
                dmi = excluded.dmi,
                adx = excluded.adx,
                rsi = excluded.rsi,
                rel_vol_ratio = excluded.rel_vol_ratio,
                rel_vol_label = excluded.rel_vol_label,
                volatility_weekly = excluded.volatility_weekly,
                ema_200 = excluded.ema_200,
                above_ema_200 = excluded.above_ema_200,
                shares_float = excluded.shares_float,
                inst_ownership = excluded.inst_ownership,
                short_float = excluded.short_float,
                perf_others_score = excluded.perf_others_score,
                strategy_score = excluded.strategy_score,
                strategy_max_score = excluded.strategy_max_score,
                strategy_status = excluded.strategy_status,
                passed_rules_json = excluded.passed_rules_json,
                failed_rules_json = excluded.failed_rules_json,
                market_cap = excluded.market_cap,
                pe_ratio = excluded.pe_ratio,
                revenue_growth = excluded.revenue_growth,
                profit_margin = excluded.profit_margin,
                debt_to_equity = excluded.debt_to_equity
            """
        )

        # Deduplicate within the same scan batch by (scan_date, earnings_date, ticker)
        deduped_rows: Dict[Tuple[str, Any, Any], Tuple[Any, ...]] = {}
        for rec in to_store:
            key = (scan_date, rec.get("earnings_date"), rec.get("ticker"))
            deduped_rows[key] = (
                run_id,
                scan_date,
                rec.get("earnings_date"),
                rec.get("days_before_earnings", 0),
                rec.get("report_timing", "TBD"),
                rec.get("ticker"),
                rec.get("company_name"),
                rec.get("exchange"),
                rec.get("sector"),
                rec.get("price"),
                rec.get("perf_quarter"),
                rec.get("earnings_volatility"),
                rec.get("dmi"),
                rec.get("adx"),
                rec.get("rsi"),
                rec.get("rel_vol_ratio"),
                rec.get("rel_vol_label"),
                rec.get("volatility_weekly"),
                rec.get("ema_200"),
                1 if rec.get("above_ema_200") else 0 if rec.get("above_ema_200") is not None else None,
                rec.get("shares_float"),
                rec.get("inst_ownership"),
                rec.get("short_float"),
                rec.get("perf_others_score"),
                rec.get("perf_others_total", 6),
                rec.get("strategy_score"),
                rec.get("strategy_max_score"),
                rec.get("strategy_status"),
                json.dumps(rec.get("passed_rules", [])),
                json.dumps(rec.get("failed_rules", [])),
                rec.get("market_cap"),
                rec.get("pe_ratio"),
                rec.get("revenue_growth"),
                rec.get("profit_margin"),
                rec.get("debt_to_equity"),
                now_iso,
            )
        if deduped_rows:
            cur.executemany(upsert_sql, list(deduped_rows.values()))
    return run_id


def query_history(
    status: Optional[str] = None,
    ticker: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    only_taken: bool = False,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    clauses = []
    params: List[Any] = []
    if status and status != "ALL":
        clauses.append("strategy_status = ?")
        params.append(status)
    if ticker:
        clauses.append("UPPER(ticker) LIKE ?")
        params.append(f"%{ticker.upper()}%")
    if date_from:
        clauses.append("earnings_date >= ?")
        params.append(date_from)
    if date_to:
        clauses.append("earnings_date <= ?")
        params.append(date_to)
    if only_taken:
        clauses.append("user_taken = 1")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT * FROM scan_records
        {where_sql}
        ORDER BY earnings_date DESC, strategy_score DESC, ticker ASC
        LIMIT ?
    """
    params.append(limit)
    with get_conn() as conn:
        rows = _exec(conn, sql, tuple(params)).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            d["passed_rules"] = json.loads(d.pop("passed_rules_json") or "[]")
            d["failed_rules"] = json.loads(d.pop("failed_rules_json") or "[]")
            result.append(d)
        return result


def get_scan_runs(limit: int = 30) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = _exec(conn, "SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def update_record_journal(
    record_id: int,
    user_taken: Optional[bool] = None,
    user_entry_price: Optional[float] = None,
    user_exit_price: Optional[float] = None,
    user_notes: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        existing = _exec(conn, "SELECT * FROM scan_records WHERE id = ?", (record_id,)).fetchone()
        if not existing:
            return None
        taken_val = (1 if user_taken else 0) if user_taken is not None else existing["user_taken"]
        entry_val = user_entry_price if user_entry_price is not None else existing["user_entry_price"]
        exit_val = user_exit_price if user_exit_price is not None else existing["user_exit_price"]
        notes_val = user_notes if user_notes is not None else existing["user_notes"]
        _exec(
            conn,
            """
            UPDATE scan_records
            SET user_taken = ?, user_entry_price = ?, user_exit_price = ?, user_notes = ?
            WHERE id = ?
            """,
            (taken_val, entry_val, exit_val, notes_val, record_id),
        )
        updated = _exec(conn, "SELECT * FROM scan_records WHERE id = ?", (record_id,)).fetchone()
        return dict(updated) if updated else None


def update_record_outcome(record_id: int, outcome: Dict[str, Any]) -> None:
    with get_conn() as conn:
        _exec(
            conn,
            """
            UPDATE scan_records
            SET pre_earnings_close = ?,
                post_1d_close = ?,
                post_5d_close = ?,
                post_30d_close = ?,
                latest_price = ?,
                pre_earnings_return_pct = ?,
                post_1d_return_pct = ?,
                post_5d_return_pct = ?,
                current_return_pct = ?,
                outcome_updated_at = ?
            WHERE id = ?
            """,
            (
                outcome.get("pre_earnings_close"),
                outcome.get("post_1d_close"),
                outcome.get("post_5d_close"),
                outcome.get("post_30d_close"),
                outcome.get("latest_price"),
                outcome.get("pre_earnings_return_pct"),
                outcome.get("post_1d_return_pct"),
                outcome.get("post_5d_return_pct"),
                outcome.get("current_return_pct"),
                utc_now_iso(),
                record_id,
            ),
        )


def compute_analytics() -> Dict[str, Any]:
    """Compute factor-by-factor performance analytics across historical records."""
    records = query_history(limit=5000)
    total_records = len(records)

    def summarize(group: List[Dict[str, Any]], metric_key: str) -> Dict[str, Any]:
        vals = [r[metric_key] for r in group if r.get(metric_key) is not None]
        if not vals:
            return {"count": len(group), "evaluated": 0, "win_rate": None, "avg_return": None, "best": None, "worst": None}
        wins = sum(1 for v in vals if v > 0)
        return {
            "count": len(group),
            "evaluated": len(vals),
            "win_rate": round(wins / len(vals) * 100, 1),
            "avg_return": round(sum(vals) / len(vals), 2),
            "best": round(max(vals), 2),
            "worst": round(min(vals), 2),
        }

    evaluated_pre = [r for r in records if r.get("pre_earnings_return_pct") is not None]
    evaluated_post = [r for r in records if r.get("post_1d_return_pct") is not None]

    pass_group = [r for r in records if r.get("strategy_status") == "PASS"]
    watch_group = [r for r in records if r.get("strategy_status") == "WATCHLIST"]
    fail_group = [r for r in records if r.get("strategy_status") == "FAIL"]

    factors = {
        "By Strategy Status": {
            "PASS": summarize(pass_group, "pre_earnings_return_pct"),
            "WATCHLIST": summarize(watch_group, "pre_earnings_return_pct"),
            "FAIL": summarize(fail_group, "pre_earnings_return_pct"),
        },
        "By EMA 200 Position": {
            "Above EMA 200": summarize([r for r in records if r.get("above_ema_200") == 1], "pre_earnings_return_pct"),
            "Below EMA 200": summarize([r for r in records if r.get("above_ema_200") == 0], "pre_earnings_return_pct"),
        },
        "By Relative Volume": {
            "GOOD": summarize([r for r in records if (r.get("rel_vol_label") or "").upper() == "GOOD"], "pre_earnings_return_pct"),
            "BAD": summarize([r for r in records if (r.get("rel_vol_label") or "").upper() == "BAD"], "pre_earnings_return_pct"),
        },
        "By Report Timing": {
            "Pre-Market (BMO)": summarize([r for r in records if r.get("report_timing") == "BMO"], "pre_earnings_return_pct"),
            "After-Market (AMC)": summarize([r for r in records if r.get("report_timing") == "AMC"], "pre_earnings_return_pct"),
        },
        "By Perf Others Score": {
            "Strong (4/6 - 6/6)": summarize([r for r in records if (r.get("perf_others_score") or 0) >= 4], "pre_earnings_return_pct"),
            "Weak (0/6 - 3/6)": summarize([r for r in records if r.get("perf_others_score") is not None and r.get("perf_others_score") <= 3], "pre_earnings_return_pct"),
        },
    }

    top_winners = sorted(
        [r for r in records if r.get("pre_earnings_return_pct") is not None],
        key=lambda x: x["pre_earnings_return_pct"],
        reverse=True,
    )[:10]
    top_losers = sorted(
        [r for r in records if r.get("pre_earnings_return_pct") is not None],
        key=lambda x: x["pre_earnings_return_pct"],
    )[:10]

    return {
        "total_records": total_records,
        "evaluated_pre_earnings_count": len(evaluated_pre),
        "evaluated_post_1d_count": len(evaluated_post),
        "overall_pre_earnings": summarize(records, "pre_earnings_return_pct"),
        "overall_post_1d": summarize(records, "post_1d_return_pct"),
        "overall_post_5d": summarize(records, "post_5d_return_pct"),
        "factors": factors,
        "top_winners": top_winners,
        "top_losers": top_losers,
    }


# =========================================================================
# TEST 5K DEMO PORTFOLIO PERSISTENCE
# =========================================================================
def get_test5k_account() -> Dict[str, Any]:
    with get_conn() as conn:
        row = _exec(conn, "SELECT * FROM test5k_account WHERE id = 1").fetchone()
        if not row:
            now_iso = utc_now_iso()
            _exec(
                conn,
                "INSERT INTO test5k_account (id, starting_balance, cash_balance, auto_enabled, max_positions, risk_pct_per_trade, updated_at) VALUES (1, 5000.0, 5000.0, 1, 10, 1.0, ?)",
                (now_iso,),
            )
            row = _exec(conn, "SELECT * FROM test5k_account WHERE id = 1").fetchone()
        return dict(row)


def update_test5k_account(
    auto_enabled: Optional[bool] = None,
    max_positions: Optional[int] = None,
    risk_pct_per_trade: Optional[float] = None,
    last_cycle_at: Optional[str] = None,
) -> Dict[str, Any]:
    acc = get_test5k_account()
    new_auto = int(auto_enabled) if auto_enabled is not None else int(acc["auto_enabled"])
    new_max = int(max_positions) if max_positions is not None else int(acc["max_positions"])
    new_risk = float(risk_pct_per_trade) if risk_pct_per_trade is not None else float(acc["risk_pct_per_trade"])
    new_cycle = last_cycle_at if last_cycle_at is not None else acc.get("last_cycle_at")
    now_iso = utc_now_iso()
    with get_conn() as conn:
        _exec(
            conn,
            "UPDATE test5k_account SET auto_enabled = ?, max_positions = ?, risk_pct_per_trade = ?, last_cycle_at = ?, updated_at = ? WHERE id = 1",
            (new_auto, new_max, new_risk, new_cycle, now_iso),
        )
    return get_test5k_account()


def reset_test5k_account(starting_balance: float = 5000.0, max_positions: int = 10) -> Dict[str, Any]:
    now_iso = utc_now_iso()
    bal = round(float(starting_balance), 2)
    with get_conn() as conn:
        _exec(conn, "DELETE FROM test5k_trades WHERE COALESCE(trader_role, 'AGENT') = 'AGENT'")
        _exec(
            conn,
            """
            INSERT INTO test5k_account (id, starting_balance, cash_balance, auto_enabled, max_positions, risk_pct_per_trade, last_cycle_at, updated_at)
            VALUES (1, ?, ?, 1, ?, 1.0, NULL, ?)
            ON CONFLICT(id) DO UPDATE SET
                starting_balance = excluded.starting_balance,
                cash_balance = excluded.cash_balance,
                max_positions = excluded.max_positions,
                risk_pct_per_trade = excluded.risk_pct_per_trade,
                last_cycle_at = NULL,
                updated_at = excluded.updated_at
            """,
            (bal, bal, int(max_positions), now_iso),
        )
    return get_test5k_account()


def insert_test5k_trade(trade: Dict[str, Any]) -> Dict[str, Any]:
    """Insert an AGENT or USER trade; deduct cash_balance only for AGENT demo wallet."""
    now_iso = utc_now_iso()
    role = (trade.get("trader_role") or "AGENT").upper()
    init_status = trade.get("status") or "OPEN"
    entry = round(float(trade["entry_price"]), 2)
    sl = round(float(trade["stop_loss"]), 2)
    tp = round(float(trade["take_profit"]), 2)
    shares = round(float(trade["shares"]), 4)
    alloc = round(float(trade.get("allocated_capital") or (shares * entry)), 2)

    exit_px = round(float(trade["exit_price"]), 2) if (init_status != "OPEN" and trade.get("exit_price") is not None) else None
    realized = None
    ret_pct = None
    r_mult = None
    closed_at = None
    cur_px = round(float(trade.get("current_price") or entry), 2)
    if init_status != "OPEN" and exit_px is not None:
        realized = round((exit_px - entry) * shares, 2)
        ret_pct = round(((exit_px - entry) / entry) * 100.0, 2) if entry > 0 else 0.0
        risk_ps = max(0.01, entry - sl)
        r_mult = round((exit_px - entry) / risk_ps, 2)
        closed_at = trade.get("closed_at") or now_iso
        cur_px = exit_px

    with get_conn() as conn:
        if role == "AGENT":
            acc = _exec(conn, "SELECT cash_balance FROM test5k_account WHERE id = 1").fetchone()
            cash = float(acc["cash_balance"]) if acc else 5000.0
            if alloc > cash + 0.05:
                raise ValueError(f"Insufficient cash balance (${cash:.2f}) for allocation (${alloc:.2f}).")
            new_cash = round(max(0.0, cash - alloc), 2)
            _exec(
                conn,
                "UPDATE test5k_account SET cash_balance = ?, updated_at = ? WHERE id = 1",
                (new_cash, now_iso),
            )
        cur = _exec(
            conn,
            """
            INSERT INTO test5k_trades (
                ticker, company_name, strategy_name, strategy_detail, action_signal, composite_score,
                entry_price, stop_loss, take_profit, shares, allocated_capital,
                risk_amount, target_profit_amount, rr_ratio, current_price, unrealized_pnl,
                status, exit_price, realized_pnl, return_pct, r_multiple, exit_reason,
                trader_role, notes, opened_at, closed_at, last_checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (
                trade["ticker"].upper(),
                trade.get("company_name"),
                trade["strategy_name"],
                trade.get("strategy_detail"),
                trade.get("action_signal"),
                trade.get("composite_score"),
                entry,
                sl,
                tp,
                shares,
                alloc,
                round(float(trade["risk_amount"]), 2),
                round(float(trade["target_profit_amount"]), 2),
                round(float(trade.get("rr_ratio", 3.0)), 2),
                cur_px,
                0.0,
                init_status,
                exit_px,
                realized,
                ret_pct,
                r_mult,
                trade.get("exit_reason"),
                role,
                trade.get("notes"),
                trade.get("opened_at") or now_iso,
                closed_at,
                now_iso,
            ),
        )
        row = cur.fetchone()
        trade_id = int(row["id"])
        created = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(created)


def update_open_test5k_mark_to_market(trade_id: int, current_price: float) -> None:
    now_iso = utc_now_iso()
    with get_conn() as conn:
        row = _exec(conn, "SELECT entry_price, shares, status FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        if not row or row["status"] != "OPEN":
            return
        cur_p = round(float(current_price), 2)
        unreal = round((cur_p - float(row["entry_price"])) * float(row["shares"]), 2)
        _exec(
            conn,
            "UPDATE test5k_trades SET current_price = ?, unrealized_pnl = ?, last_checked_at = ? WHERE id = ?",
            (cur_p, unreal, now_iso, trade_id),
        )


def close_test5k_trade(
    trade_id: int,
    exit_price: float,
    status: str,
    exit_reason: str,
    closed_at: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    now_iso = utc_now_iso()
    close_ts = closed_at or now_iso
    with get_conn() as conn:
        row = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        if not row or row["status"] != "OPEN":
            return dict(row) if row else None

        entry = float(row["entry_price"])
        sl = float(row["stop_loss"])
        shares = float(row["shares"])
        alloc = float(row["allocated_capital"])
        ex_px = round(float(exit_price), 2)
        proceeds = round(shares * ex_px, 2)
        realized = round(proceeds - alloc, 2)
        ret_pct = round(((ex_px - entry) / entry) * 100.0, 2) if entry > 0 else 0.0
        risk_ps = max(0.01, entry - sl)
        r_mult = round((ex_px - entry) / risk_ps, 2)

        role = (row.get("trader_role") or "AGENT").upper() if hasattr(row, "get") else (row["trader_role"] or "AGENT").upper()
        if role == "AGENT":
            acc = _exec(conn, "SELECT cash_balance FROM test5k_account WHERE id = 1").fetchone()
            cash = float(acc["cash_balance"]) if acc else 0.0
            _exec(
                conn,
                "UPDATE test5k_account SET cash_balance = ?, updated_at = ? WHERE id = 1",
                (round(cash + proceeds, 2), now_iso),
            )
        _exec(
            conn,
            """
            UPDATE test5k_trades
            SET status = ?, exit_price = ?, current_price = ?, unrealized_pnl = 0.0,
                realized_pnl = ?, return_pct = ?, r_multiple = ?, exit_reason = ?,
                closed_at = ?, last_checked_at = ?
            WHERE id = ?
            """,
            (status, ex_px, ex_px, realized, ret_pct, r_mult, exit_reason, close_ts, now_iso, trade_id),
        )
        updated = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(updated)


def delete_user_journal_trade(trade_id: int) -> bool:
    with get_conn() as conn:
        cur = _exec(
            conn,
            "DELETE FROM test5k_trades WHERE id = ? AND COALESCE(trader_role, 'AGENT') = 'USER'",
            (trade_id,),
        )
        return cur.rowcount > 0


def list_test5k_trades(
    strategy_name: Optional[str] = None,
    status: Optional[str] = None,
    trader_role: Optional[str] = None,
    limit: int = 500,
) -> List[Dict[str, Any]]:
    clauses: List[str] = []
    params: List[Any] = []
    if strategy_name and strategy_name != "ALL":
        clauses.append("strategy_name = ?")
        params.append(strategy_name)
    if status and status != "ALL":
        clauses.append("status = ?")
        params.append(status)
    if trader_role and trader_role != "ALL":
        clauses.append("COALESCE(trader_role, 'AGENT') = ?")
        params.append(trader_role.upper())
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)
    with get_conn() as conn:
        rows = _exec(
            conn,
            f"SELECT * FROM test5k_trades {where} ORDER BY id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
    return [dict(r) for r in rows]
