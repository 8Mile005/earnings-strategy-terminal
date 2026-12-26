"""Main Market Coordinator Agent: orchestrates verified scanning, archival, and outcome tracking."""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from .database import (
    compute_analytics,
    db_backend_label,
    get_settings,
    query_history,
    save_scan_snapshot,
    update_record_outcome,
)
from .market_data import (
    NY_TZ,
    clear_market_cache,
    compute_outcome_for_record,
    is_us_trading_day,
    ny_now,
    ny_today,
    scan_upcoming_earnings_with_audit,
    trading_days_between,
)
from .strategy import evaluate_strategy

logger = logging.getLogger(__name__)


def _market_session_label() -> str:
    now = ny_now()
    if not is_us_trading_day(now.date()):
        return "CLOSED (Weekend/Holiday)"
    hm = now.hour * 60 + now.minute
    if hm < 9 * 60 + 30:
        return "PRE-MARKET" if hm >= 4 * 60 else "OVERNIGHT"
    if hm < 16 * 60:
        return "MARKET OPEN"
    if hm < 20 * 60:
        return "AFTER-HOURS"
    return "CLOSED"


class MainMarketAgent:
    """Central autonomous coordinator that keeps scans, history, and outcomes accurate and synchronized."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.state: str = "INITIALIZING"
        self.cycle_count: int = 0
        self.last_cycle_started_at: Optional[str] = None
        self.last_cycle_finished_at: Optional[str] = None
        self.last_cycle_duration_sec: Optional[float] = None
        self.next_cycle_at: Optional[str] = None
        self.last_error: Optional[str] = None

        self.raw_stocks: List[Dict[str, Any]] = []
        self.scanned_at: Optional[str] = None
        self.ny_scan_date: Optional[str] = None
        self.cached_lookahead_days: Optional[int] = None
        self.audit: Dict[str, Any] = {}
        self.last_outcomes_updated: int = 0
        self.last_scan_run_id: Optional[int] = None

    def start_background_loop(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="MainMarketAgent", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _loop(self) -> None:
        # Short initial delay so HTTP server healthcheck passes immediately on boot
        if self._stop_event.wait(2.5):
            return
        while not self._stop_event.is_set():
            try:
                self.run_cycle(force_refresh=True, refresh_outcomes=True)
            except Exception as exc:
                logger.exception("MainMarketAgent cycle failed: %s", exc)
                self.state = "ERROR"
                self.last_error = str(exc)

            # Poll faster during active US trading hours (20m), slower off-hours (60m)
            session = _market_session_label()
            interval_sec = 1200 if session in ("PRE-MARKET", "MARKET OPEN", "AFTER-HOURS") else 3600
            self.next_cycle_at = (ny_now() + timedelta(seconds=interval_sec)).strftime("%Y-%m-%d %H:%M:%S %Z")
            if self._stop_event.wait(interval_sec):
                return

    def _refresh_days_before(self, stocks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        today_d = ny_today()
        refreshed = []
        for s in stocks:
            item = dict(s)
            ed_str = item.get("earnings_date")
            if ed_str:
                try:
                    ed_d = datetime.strptime(ed_str, "%Y-%m-%d").date()
                    item["days_before_earnings"] = trading_days_between(today_d, ed_d) if ed_d >= today_d else -1
                except ValueError:
                    pass
            refreshed.append(item)
        return [x for x in refreshed if x.get("days_before_earnings", 0) >= 0]

    def get_evaluated_stocks(self, settings: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        active_settings = settings or get_settings()
        fresh_raw = self._refresh_days_before(self.raw_stocks)
        evaluated = [evaluate_strategy(s, active_settings) for s in fresh_raw]
        evaluated.sort(
            key=lambda x: (
                x.get("days_before_earnings", 99),
                {"PASS": 0, "WATCHLIST": 1, "FAIL": 2}.get(x.get("strategy_status", "FAIL"), 3),
                -(x.get("strategy_score") or 0),
                x.get("ticker") or "",
            )
        )
        return evaluated

    def refresh_completed_outcomes(self, limit: int = 80) -> Dict[str, Any]:
        records = query_history(limit=limit)
        today_str = ny_today().strftime("%Y-%m-%d")
        eligible = [
            r for r in records
            if r.get("price_at_scan") and (r.get("earnings_date") or "9999-99-99") <= today_str
        ]
        if not eligible:
            eligible = [r for r in records if r.get("price_at_scan")][:40]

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
                try:
                    outcome = fut.result()
                    if outcome:
                        update_record_outcome(rec_id, outcome)
                        updated_count += 1
                except Exception:
                    continue

        self.last_outcomes_updated = updated_count
        return {"checked": len(eligible), "updated": updated_count}

    def run_cycle(
        self,
        force_refresh: bool = False,
        lookahead_days: Optional[int] = None,
        save_to_history: Optional[bool] = None,
        only_save_matching: bool = False,
        only_save_passed: bool = True,
        refresh_outcomes: bool = False,
    ) -> Dict[str, Any]:
        with self._lock:
            t0 = time.time()
            self.state = "SCANNING"
            self.last_error = None
            self.last_cycle_started_at = ny_now().strftime("%Y-%m-%d %H:%M:%S %Z")

            settings = get_settings()
            eff_lookahead = lookahead_days if lookahead_days is not None else int(settings.get("lookahead_days", 7))
            rel_thresh = float(settings.get("rel_vol_good_threshold", 1.0))
            exchanges = settings.get("exchanges", ["NYSE", "NASDAQ", "AMEX"])
            today_str = ny_today().strftime("%Y-%m-%d")

            needs_scan = (
                force_refresh
                or not self.raw_stocks
                or self.ny_scan_date != today_str
                or self.cached_lookahead_days != eff_lookahead
            )

            if needs_scan:
                if force_refresh:
                    clear_market_cache()
                raw_stocks, audit = scan_upcoming_earnings_with_audit(
                    lookahead_days=eff_lookahead,
                    rel_vol_threshold=rel_thresh,
                    allowed_exchanges=exchanges,
                )
                self.raw_stocks = raw_stocks
                self.audit = audit
                self.scanned_at = ny_now().strftime("%Y-%m-%d %H:%M %Z")
                self.ny_scan_date = today_str
                self.cached_lookahead_days = eff_lookahead

            evaluated = self.get_evaluated_stocks(settings)

            should_save = (
                save_to_history
                if save_to_history is not None
                else bool(settings.get("auto_save_history", True))
            )
            scan_run_id = self.last_scan_run_id
            if should_save and evaluated and needs_scan:
                dates = [s["earnings_date"] for s in evaluated if s.get("earnings_date")]
                w_start = min(dates) if dates else today_str
                w_end = max(dates) if dates else w_start
                scan_run_id = save_scan_snapshot(
                    window_start=w_start,
                    window_end=w_end,
                    records=evaluated,
                    settings=settings,
                    only_save_matching=only_save_matching,
                    only_save_passed=only_save_passed,
                )
                self.last_scan_run_id = scan_run_id
                try:
                    from .alerts import send_push_alert

                    passes = [s["ticker"] for s in evaluated if s.get("strategy_status") == "PASS"]
                    ignitions = [s["ticker"] for s in evaluated if s.get("ignition_status") == "IGNITION"]
                    if passes or ignitions:
                        send_push_alert(
                            "EarningsEdge Live Scan Signal",
                            f"PASS ({len(passes)}): {', '.join(passes[:8]) or 'None'}\nIGNITION +20% ({len(ignitions)}): {', '.join(ignitions[:8]) or 'None'}",
                        )
                except Exception:
                    pass

            if refresh_outcomes:
                self.state = "UPDATING_OUTCOMES"
                self.refresh_completed_outcomes(limit=80)

            self.cycle_count += 1
            self.last_cycle_duration_sec = round(time.time() - t0, 2)
            self.last_cycle_finished_at = ny_now().strftime("%Y-%m-%d %H:%M:%S %Z")
            self.state = "READY"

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
                "scanned_at": self.scanned_at,
                "ny_today": today_str,
                "scan_run_id": scan_run_id,
            }

            return {
                "summary": summary,
                "settings": settings,
                "stocks": evaluated,
                "agent": self.get_status(),
            }

    def get_status(self) -> Dict[str, Any]:
        now_ny = ny_now()
        return {
            "name": "MainMarketAgent",
            "state": self.state,
            "ny_time": now_ny.strftime("%Y-%m-%d %H:%M:%S %Z"),
            "ny_today": now_ny.strftime("%Y-%m-%d"),
            "market_session": _market_session_label(),
            "db_backend": db_backend_label(),
            "cycle_count": self.cycle_count,
            "last_cycle_started_at": self.last_cycle_started_at,
            "last_cycle_finished_at": self.last_cycle_finished_at,
            "last_cycle_duration_sec": self.last_cycle_duration_sec,
            "next_cycle_at": self.next_cycle_at,
            "last_outcomes_updated": self.last_outcomes_updated,
            "last_error": self.last_error,
            "audit": self.audit,
        }


main_agent = MainMarketAgent()
