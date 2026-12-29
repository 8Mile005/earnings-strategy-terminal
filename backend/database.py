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
    "alerts_enabled": False,
    "telegram_bot_token": "",
    "telegram_chat_id": "",
    "discord_webhook_url": "",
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
                starting_balance {float_t} NOT NULL DEFAULT 10000.0,
                cash_balance {float_t} NOT NULL DEFAULT 10000.0,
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
                side TEXT NOT NULL DEFAULT 'LONG',
                setup_tag TEXT,
                execution_grade TEXT,
                emotion_tag TEXT,
                fees {float_t} NOT NULL DEFAULT 0.0,
                lessons TEXT,
                why_taken TEXT,
                macro_context TEXT,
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
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS side TEXT NOT NULL DEFAULT 'LONG'")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS setup_tag TEXT")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS execution_grade TEXT")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS emotion_tag TEXT")
            _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS fees {float_t} NOT NULL DEFAULT 0.0")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS lessons TEXT")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS why_taken TEXT")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS macro_context TEXT")
            _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS mfe_r {float_t}")
            _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS mae_r {float_t}")
            _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS mfe_pct {float_t}")
            _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS mae_pct {float_t}")
            _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS highest_price {float_t}")
            _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS lowest_price {float_t}")
            _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN IF NOT EXISTS breakeven_armed INTEGER NOT NULL DEFAULT 0")
            _exec(conn, "ALTER TABLE test5k_account ADD COLUMN IF NOT EXISTS exit_profile TEXT NOT NULL DEFAULT 'BREAKEVEN_1_5R'")
        else:
            cols = {r["name"] for r in _exec(conn, "PRAGMA table_info(test5k_trades)").fetchall()}
            if "trader_role" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN trader_role TEXT NOT NULL DEFAULT 'AGENT'")
            if "notes" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN notes TEXT")
            if "side" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN side TEXT NOT NULL DEFAULT 'LONG'")
            if "setup_tag" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN setup_tag TEXT")
            if "execution_grade" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN execution_grade TEXT")
            if "emotion_tag" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN emotion_tag TEXT")
            if "fees" not in cols:
                _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN fees {float_t} NOT NULL DEFAULT 0.0")
            if "lessons" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN lessons TEXT")
            if "why_taken" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN why_taken TEXT")
            if "macro_context" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN macro_context TEXT")
            if "mfe_r" not in cols:
                _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN mfe_r {float_t}")
            if "mae_r" not in cols:
                _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN mae_r {float_t}")
            if "mfe_pct" not in cols:
                _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN mfe_pct {float_t}")
            if "mae_pct" not in cols:
                _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN mae_pct {float_t}")
            if "highest_price" not in cols:
                _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN highest_price {float_t}")
            if "lowest_price" not in cols:
                _exec(conn, f"ALTER TABLE test5k_trades ADD COLUMN lowest_price {float_t}")
            if "breakeven_armed" not in cols:
                _exec(conn, "ALTER TABLE test5k_trades ADD COLUMN breakeven_armed INTEGER NOT NULL DEFAULT 0")
            acc_cols = {r["name"] for r in _exec(conn, "PRAGMA table_info(test5k_account)").fetchall()}
            if "exit_profile" not in acc_cols:
                _exec(conn, "ALTER TABLE test5k_account ADD COLUMN exit_profile TEXT NOT NULL DEFAULT 'BREAKEVEN_1_5R'")

        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_status ON test5k_trades(status)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_strategy ON test5k_trades(strategy_name)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_ticker ON test5k_trades(ticker)")
        _exec(conn, "CREATE INDEX IF NOT EXISTS idx_test5k_role ON test5k_trades(trader_role)")

        existing_t5k = _exec(conn, "SELECT id, starting_balance, cash_balance, max_positions FROM test5k_account WHERE id = 1").fetchone()
        if not existing_t5k:
            _exec(
                conn,
                "INSERT INTO test5k_account (id, starting_balance, cash_balance, auto_enabled, max_positions, risk_pct_per_trade, updated_at) VALUES (1, 18000.0, 18000.0, 1, 18, 1.0, ?)",
                (utc_now_iso(),),
            )
        elif float(existing_t5k["starting_balance"] or 0.0) < 18000.0:
            delta = round(18000.0 - float(existing_t5k["starting_balance"] or 0.0), 2)
            expanded_cash = round(float(existing_t5k["cash_balance"] or 0.0) + delta, 2)
            new_max_pos = max(18, int(existing_t5k["max_positions"] or 10))
            _exec(
                conn,
                "UPDATE test5k_account SET starting_balance = 18000.0, cash_balance = ?, max_positions = ?, updated_at = ? WHERE id = 1",
                (expanded_cash, new_max_pos, utc_now_iso()),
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
                "INSERT INTO test5k_account (id, starting_balance, cash_balance, auto_enabled, max_positions, risk_pct_per_trade, updated_at) VALUES (1, 18000.0, 18000.0, 1, 18, 1.0, ?)",
                (now_iso,),
            )
            row = _exec(conn, "SELECT * FROM test5k_account WHERE id = 1").fetchone()
        return dict(row)


def update_test5k_account(
    auto_enabled: Optional[bool] = None,
    max_positions: Optional[int] = None,
    risk_pct_per_trade: Optional[float] = None,
    last_cycle_at: Optional[str] = None,
    exit_profile: Optional[str] = None,
) -> Dict[str, Any]:
    acc = get_test5k_account()
    new_auto = int(auto_enabled) if auto_enabled is not None else int(acc["auto_enabled"])
    new_max = int(max_positions) if max_positions is not None else int(acc["max_positions"])
    new_risk = float(risk_pct_per_trade) if risk_pct_per_trade is not None else float(acc["risk_pct_per_trade"])
    new_cycle = last_cycle_at if last_cycle_at is not None else acc.get("last_cycle_at")
    valid_profiles = {"STATIC_3R", "BREAKEVEN_1_5R", "TRAILING_2R"}
    new_profile = exit_profile if exit_profile in valid_profiles else (acc.get("exit_profile") or "BREAKEVEN_1_5R")
    now_iso = utc_now_iso()
    with get_conn() as conn:
        _exec(
            conn,
            "UPDATE test5k_account SET auto_enabled = ?, max_positions = ?, risk_pct_per_trade = ?, last_cycle_at = ?, exit_profile = ?, updated_at = ? WHERE id = 1",
            (new_auto, new_max, new_risk, new_cycle, new_profile, now_iso),
        )
    return get_test5k_account()


def reset_test5k_account(starting_balance: float = 18000.0, max_positions: int = 18) -> Dict[str, Any]:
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


def _compute_trade_metrics(
    side: str,
    entry: float,
    sl: float,
    tp: float,
    shares: float,
    fees: float,
    status: str,
    exit_px: Optional[float],
    cur_px: Optional[float],
) -> Dict[str, Any]:
    """Compute directional P&L, % return, R-multiple, and planned R:R for LONG or SHORT."""
    is_short = (side or "LONG").upper() == "SHORT"
    direction = -1.0 if is_short else 1.0
    risk_ps = max(0.01, (sl - entry) if is_short else (entry - sl))
    reward_ps = max(0.0, (entry - tp) if is_short else (tp - entry))
    rr = round(reward_ps / risk_ps, 2)
    alloc = round(entry * shares, 2)
    risk_amt = round(risk_ps * shares, 2)
    tp_amt = round(reward_ps * shares, 2)
    fee_val = round(max(0.0, float(fees or 0.0)), 2)

    if status != "OPEN" and exit_px is not None:
        gross = (exit_px - entry) * direction * shares
        realized = round(gross - fee_val, 2)
        ret_pct = round((((exit_px - entry) * direction) / entry) * 100.0, 2) if entry > 0 else 0.0
        r_mult = round(((exit_px - entry) * direction) / risk_ps, 2)
        unreal = 0.0
        eff_cur = round(exit_px, 2)
    else:
        eff_cur = round(float(cur_px if cur_px is not None else entry), 2)
        gross_u = (eff_cur - entry) * direction * shares
        unreal = round(gross_u - fee_val, 2)
        realized = None
        ret_pct = None
        r_mult = None

    return {
        "allocated_capital": alloc,
        "risk_amount": risk_amt,
        "target_profit_amount": tp_amt,
        "rr_ratio": rr,
        "current_price": eff_cur,
        "unrealized_pnl": unreal,
        "realized_pnl": realized,
        "return_pct": ret_pct,
        "r_multiple": r_mult,
        "fees": fee_val,
    }


def insert_test5k_trade(trade: Dict[str, Any]) -> Dict[str, Any]:
    """Insert an AGENT or USER trade; deduct cash_balance only for AGENT demo wallet."""
    now_iso = utc_now_iso()
    role = (trade.get("trader_role") or "AGENT").upper()
    side = (trade.get("side") or "LONG").upper()
    init_status = trade.get("status") or "OPEN"
    entry = round(float(trade["entry_price"]), 2)
    sl = round(float(trade["stop_loss"]), 2)
    tp = round(float(trade["take_profit"]), 2)
    shares = round(float(trade["shares"]), 4)
    fees = round(float(trade.get("fees") or 0.0), 2)
    exit_px = round(float(trade["exit_price"]), 2) if (init_status != "OPEN" and trade.get("exit_price") is not None) else None

    m = _compute_trade_metrics(
        side=side,
        entry=entry,
        sl=sl,
        tp=tp,
        shares=shares,
        fees=fees,
        status=init_status,
        exit_px=exit_px,
        cur_px=trade.get("current_price") or entry,
    )
    alloc = round(float(trade.get("allocated_capital") or m["allocated_capital"]), 2)
    closed_at = (trade.get("closed_at") or now_iso) if (init_status != "OPEN" and exit_px is not None) else None

    with get_conn() as conn:
        if role == "AGENT":
            acc = _exec(conn, "SELECT cash_balance FROM test5k_account WHERE id = 1").fetchone()
            cash = float(acc["cash_balance"]) if acc else 10000.0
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
                trader_role, notes, side, setup_tag, execution_grade, emotion_tag, fees, lessons,
                why_taken, macro_context, opened_at, closed_at, last_checked_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                round(float(trade.get("risk_amount") or m["risk_amount"]), 2),
                round(float(trade.get("target_profit_amount") or m["target_profit_amount"]), 2),
                round(float(trade.get("rr_ratio") or m["rr_ratio"]), 2),
                m["current_price"],
                m["unrealized_pnl"],
                init_status,
                exit_px,
                m["realized_pnl"],
                m["return_pct"],
                m["r_multiple"],
                trade.get("exit_reason"),
                role,
                trade.get("notes"),
                side,
                trade.get("setup_tag"),
                trade.get("execution_grade"),
                trade.get("emotion_tag"),
                m["fees"],
                trade.get("lessons"),
                trade.get("why_taken"),
                trade.get("macro_context"),
                trade.get("opened_at") or now_iso,
                closed_at,
                now_iso,
            ),
        )
        row = cur.fetchone()
        trade_id = int(row["id"])
        created = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(created)


def update_open_test5k_mark_to_market(
    trade_id: int,
    current_price: float,
    highest_price: Optional[float] = None,
    lowest_price: Optional[float] = None,
    mfe_r: Optional[float] = None,
    mae_r: Optional[float] = None,
    mfe_pct: Optional[float] = None,
    mae_pct: Optional[float] = None,
    new_stop_loss: Optional[float] = None,
    breakeven_armed: Optional[int] = None,
) -> None:
    now_iso = utc_now_iso()
    with get_conn() as conn:
        row = _exec(
            conn,
            "SELECT entry_price, stop_loss, shares, status, side, fees, highest_price, lowest_price, mfe_r, mae_r, mfe_pct, mae_pct, breakeven_armed FROM test5k_trades WHERE id = ?",
            (trade_id,),
        ).fetchone()
        if not row or row["status"] != "OPEN":
            return
        cur_p = round(float(current_price), 2)
        side = (row["side"] or "LONG").upper()
        direction = -1.0 if side == "SHORT" else 1.0
        fees = float(row["fees"] or 0.0)
        entry = float(row["entry_price"])
        unreal = round(((cur_p - entry) * direction * float(row["shares"])) - fees, 2)

        hi_p = round(max(cur_p, float(highest_price or row["highest_price"] or entry)), 2)
        lo_p = round(min(cur_p, float(lowest_price or row["lowest_price"] or entry)), 2)
        eff_mfe_r = mfe_r if mfe_r is not None else row["mfe_r"]
        eff_mae_r = mae_r if mae_r is not None else row["mae_r"]
        eff_mfe_pct = mfe_pct if mfe_pct is not None else row["mfe_pct"]
        eff_mae_pct = mae_pct if mae_pct is not None else row["mae_pct"]
        eff_sl = round(float(new_stop_loss), 2) if new_stop_loss is not None else float(row["stop_loss"])
        eff_be = int(breakeven_armed) if breakeven_armed is not None else int(row["breakeven_armed"] or 0)

        _exec(
            conn,
            """
            UPDATE test5k_trades
            SET current_price = ?, unrealized_pnl = ?, highest_price = ?, lowest_price = ?,
                mfe_r = ?, mae_r = ?, mfe_pct = ?, mae_pct = ?, stop_loss = ?, breakeven_armed = ?, last_checked_at = ?
            WHERE id = ?
            """,
            (cur_p, unreal, hi_p, lo_p, eff_mfe_r, eff_mae_r, eff_mfe_pct, eff_mae_pct, eff_sl, eff_be, now_iso, trade_id),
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

        side = (row["side"] or "LONG").upper()
        entry = float(row["entry_price"])
        sl = float(row["stop_loss"])
        tp = float(row["take_profit"])
        shares = float(row["shares"])
        fees = float(row["fees"] or 0.0)
        ex_px = round(float(exit_price), 2)
        m = _compute_trade_metrics(
            side=side, entry=entry, sl=sl, tp=tp, shares=shares, fees=fees,
            status=status, exit_px=ex_px, cur_px=ex_px,
        )

        role = (row["trader_role"] or "AGENT").upper()
        if role == "AGENT":
            acc = _exec(conn, "SELECT cash_balance FROM test5k_account WHERE id = 1").fetchone()
            cash = float(acc["cash_balance"]) if acc else 0.0
            proceeds = round(float(row["allocated_capital"]) + (m["realized_pnl"] or 0.0), 2)
            _exec(
                conn,
                "UPDATE test5k_account SET cash_balance = ?, updated_at = ? WHERE id = 1",
                (round(max(0.0, cash + proceeds), 2), now_iso),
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
            (status, ex_px, ex_px, m["realized_pnl"], m["return_pct"], m["r_multiple"], exit_reason, close_ts, now_iso, trade_id),
        )
        updated = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(updated)


def update_joint_journal_trade(trade_id: int, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Edit trade fields for USER entries, or add pro journal review notes/grades on AGENT entries."""
    now_iso = utc_now_iso()
    with get_conn() as conn:
        row = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        if not row:
            return None
        cur = dict(row)
        role = (cur.get("trader_role") or "AGENT").upper()

        setup_tag = updates["setup_tag"] if "setup_tag" in updates else cur.get("setup_tag")
        exec_grade = updates["execution_grade"] if "execution_grade" in updates else cur.get("execution_grade")
        emotion_tag = updates["emotion_tag"] if "emotion_tag" in updates else cur.get("emotion_tag")
        notes = updates["notes"] if "notes" in updates else cur.get("notes")
        lessons = updates["lessons"] if "lessons" in updates else cur.get("lessons")
        why_taken = updates["why_taken"] if "why_taken" in updates else cur.get("why_taken")

        if role != "USER":
            _exec(
                conn,
                """
                UPDATE test5k_trades
                SET setup_tag = ?, execution_grade = ?, emotion_tag = ?, notes = ?, lessons = ?, why_taken = ?, last_checked_at = ?
                WHERE id = ?
                """,
                (setup_tag, exec_grade, emotion_tag, notes, lessons, why_taken, now_iso, trade_id),
            )
            saved = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
            return dict(saved)

        ticker = (updates.get("ticker") or cur["ticker"]).strip().upper()
        strategy_name = (updates.get("strategy_name") or cur["strategy_name"]).strip()
        side = (updates.get("side") or cur.get("side") or "LONG").upper()
        if side not in ("LONG", "SHORT"):
            side = "LONG"
        entry = round(float(updates["entry_price"] if updates.get("entry_price") is not None else cur["entry_price"]), 2)
        sl = round(float(updates["stop_loss"] if updates.get("stop_loss") is not None else cur["stop_loss"]), 2)
        tp = round(float(updates["take_profit"] if updates.get("take_profit") is not None else cur["take_profit"]), 2)
        shares = round(float(updates["shares"] if updates.get("shares") is not None else cur["shares"]), 4)
        fees = round(max(0.0, float(updates["fees"] if updates.get("fees") is not None else (cur.get("fees") or 0.0))), 2)

        if entry <= 0 or shares <= 0 or sl <= 0:
            raise ValueError("Ticker, Entry (>0), Stop Loss (>0), and Shares (>0) are required.")
        if side == "LONG" and sl >= entry:
            raise ValueError("For LONG trades, Stop Loss must be below Entry price.")
        if side == "SHORT" and sl <= entry:
            raise ValueError("For SHORT trades, Stop Loss must be above Entry price.")

        raw_status = (updates.get("status") or cur["status"]).upper()
        raw_exit = updates.get("exit_price") if "exit_price" in updates else cur.get("exit_price")
        exit_px = round(float(raw_exit), 2) if (raw_status != "OPEN" and raw_exit is not None and float(raw_exit) > 0) else None
        if raw_status != "OPEN" and exit_px is None:
            raise ValueError("Exit Price is required for a CLOSED trade.")
        if raw_status == "CLOSED":
            if (side == "LONG" and exit_px >= tp) or (side == "SHORT" and exit_px <= tp):
                raw_status = "CLOSED_TP"
            elif (side == "LONG" and exit_px <= sl) or (side == "SHORT" and exit_px >= sl):
                raw_status = "CLOSED_SL"
            else:
                raw_status = "CLOSED_MANUAL"
        elif raw_status not in ("OPEN", "CLOSED_TP", "CLOSED_SL", "CLOSED_MANUAL"):
            raw_status = "OPEN"

        opened_at = updates.get("opened_at") or cur["opened_at"]
        closed_at = (updates.get("closed_at") or cur.get("closed_at") or now_iso) if raw_status != "OPEN" else None
        m = _compute_trade_metrics(
            side=side, entry=entry, sl=sl, tp=tp, shares=shares, fees=fees,
            status=raw_status, exit_px=exit_px, cur_px=cur.get("current_price") or entry,
        )

        comp_name = cur.get("company_name") if ticker == cur["ticker"] and cur.get("company_name") else ticker
        _exec(
            conn,
            """
            UPDATE test5k_trades
            SET ticker = ?, company_name = ?, strategy_name = ?, side = ?,
                entry_price = ?, stop_loss = ?, take_profit = ?, shares = ?,
                allocated_capital = ?, risk_amount = ?, target_profit_amount = ?, rr_ratio = ?,
                current_price = ?, unrealized_pnl = ?, status = ?, exit_price = ?,
                realized_pnl = ?, return_pct = ?, r_multiple = ?,
                setup_tag = ?, execution_grade = ?, emotion_tag = ?, fees = ?,
                notes = ?, lessons = ?, why_taken = ?, opened_at = ?, closed_at = ?, last_checked_at = ?
            WHERE id = ?
            """,
            (
                ticker, comp_name, strategy_name, side,
                entry, sl, tp, shares,
                m["allocated_capital"], m["risk_amount"], m["target_profit_amount"], m["rr_ratio"],
                m["current_price"], m["unrealized_pnl"], raw_status, exit_px,
                m["realized_pnl"], m["return_pct"], m["r_multiple"],
                setup_tag, exec_grade, emotion_tag, fees,
                notes, lessons, why_taken, opened_at, closed_at, now_iso, trade_id,
            ),
        )
        saved = _exec(conn, "SELECT * FROM test5k_trades WHERE id = ?", (trade_id,)).fetchone()
        return dict(saved)


def delete_user_journal_trade(trade_id: int) -> bool:
    with get_conn() as conn:
        cur = _exec(
            conn,
            "DELETE FROM test5k_trades WHERE id = ? AND COALESCE(trader_role, 'AGENT') IN ('USER', 'SUGGESTED')",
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
