"""Async Trading Control Plane Orchestrator Engine (cooperative + out-of-band)."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import math
import sqlite3
import time
from pathlib import Path
from typing import Any

from backend.adapters.base import collect_systemd_health, open_sqlite_ro
from backend.orchestrator.config import (
    BOT_CONFIGS,
    EMERGENCY_CLOSE_POSITIONS,
    FEED_STALE_SEC,
    GOLD_ROLLOVER_END_UTC,
    GOLD_ROLLOVER_START_UTC,
    MT5_AUTO_HEAL_COOLDOWN_SEC,
    MT5_FAIL_THRESHOLD,
    MT5_HEALTHCHECK_TIMEOUT_SEC,
    MT5_RECONNECT_CYCLES,
    MT5_STABLE_RESOLVE_SEC,
    MT5_TELEMETRY_STALE_SEC,
    MT5_WINDOWS_HOST,
    ORCHESTRATOR_POLL_INTERVAL_SEC,
)
from backend.orchestrator.store import ControlPlaneStore
from backend.orchestrator.telegram_router import TelegramRouter
from sdk.control_client import normalize_engine_name

logger = logging.getLogger("orchestrator.engine")

_RECENT_ERROR_WINDOW_SEC = 300.0
_STALE_QUEUE_SEC = 10.0
_WAL_BLOAT_BYTES = 64 * 1024 * 1024
_DESYNC_GRACE_SEC = 20.0
_BTC_OPEN_GRACE_SEC = 20.0
_RECONCILE_GRACE_SEC = 15.0


def _is_gold_market_open(now_utc: dt.datetime | None = None) -> bool:
    """Spot XAUUSD trades ~Sun 22:00 UTC through Fri 22:00 UTC."""
    now = now_utc or dt.datetime.now(tz=dt.timezone.utc)
    wd = now.weekday()  # Mon=0 .. Sun=6
    if wd == 5:  # Saturday closed
        return False
    if wd == 4 and now.hour >= 22:  # Friday after 22:00 UTC
        return False
    if wd == 6 and now.hour < 22:  # Sunday before 22:00 UTC
        return False
    return True


def _parse_hhmm_utc(raw: str, default: dt.time) -> dt.time:
    """Parse HH:MM UTC string safely with fallback."""
    try:
        parts = str(raw or "").strip().split(":")
        if len(parts) != 2:
            return default
        return dt.time(hour=int(parts[0]), minute=int(parts[1]))
    except (ValueError, TypeError):
        return default


def _is_gold_rollover_window(now_utc: dt.datetime | None = None) -> bool:
    """Return True during the configured daily GOLD rollover/maintenance pause (UTC)."""
    now = (now_utc or dt.datetime.now(tz=dt.timezone.utc)).astimezone(dt.timezone.utc)
    current = now.timetz().replace(tzinfo=None)
    start = _parse_hhmm_utc(GOLD_ROLLOVER_START_UTC, dt.time(0, 55))
    end = _parse_hhmm_utc(GOLD_ROLLOVER_END_UTC, dt.time(3, 5))
    if start <= end:
        return start <= current < end
    return current >= start or current < end


def _parse_iso_epoch(raw: str | None) -> float | None:
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(str(raw).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _open_bot_rw(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=1.5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=250;")
    return conn


class OrchestratorEngine:
    """Master 2.0s supervision, risk guard, anomaly detector, and out-of-band governor."""

    def __init__(self, store: ControlPlaneStore | None = None) -> None:
        self.store = store or ControlPlaneStore()
        self.telegram = TelegramRouter(self.store, self.execute_command)
        self._task: asyncio.Task | None = None
        self._mt5_stable_cycles: int = 0
        self._mt5_fail_cycles: int = 0
        self._mt5_stable_since_mono: float | None = None
        self._last_auto_heal_mono: float | None = None
        self._last_cycle_ts: float = 0.0
        self._running = False
        self._reconcile_grace_until_mono: float | None = None
        self._prev_global_state: str | None = None

    def _update_reconcile_grace_window(self, global_state: str, now_mono: float) -> bool:
        """Maintain the 15s post-startup / post-reconnect reconciliation grace window."""
        if (
            self._reconcile_grace_until_mono is None
            or now_mono + _RECONCILE_GRACE_SEC < self._reconcile_grace_until_mono - 1.0
        ):
            self._reconcile_grace_until_mono = now_mono + _RECONCILE_GRACE_SEC
        elif self._prev_global_state == "MT5_OFFLINE" and global_state in {"RUNNING", "ONLINE"}:
            self._reconcile_grace_until_mono = now_mono + _RECONCILE_GRACE_SEC
        self._prev_global_state = global_state
        return now_mono < self._reconcile_grace_until_mono

    def is_in_reconcile_grace(self, now_mono: float | None = None) -> bool:
        if self._reconcile_grace_until_mono is None:
            return True
        cur = time.monotonic() if now_mono is None else now_mono
        return cur < self._reconcile_grace_until_mono

    def start(self, *, start_telegram: bool = True) -> None:
        self._running = True
        if start_telegram:
            self.telegram.start()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())
            logger.info("OrchestratorEngine loop started (interval=%.1fs)", ORCHESTRATOR_POLL_INTERVAL_SEC)

    async def stop(self) -> None:
        self._running = False
        await self.telegram.stop()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        while self._running:
            t0 = time.monotonic()
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Orchestrator cycle error: %s", exc)
            elapsed = time.monotonic() - t0
            sleep_for = max(0.2, ORCHESTRATOR_POLL_INTERVAL_SEC - elapsed)
            await asyncio.sleep(sleep_for)

    async def run_cycle(self) -> dict[str, Any]:
        """Execute a single 2.0s supervision cycle across all 3 engines + MT5 bridge."""
        now = time.time()
        self._last_cycle_ts = now
        cp = self.store.get_control_plane()

        # 1. Gather systemd health + read-only DB probes + optional Windows host check concurrently
        health_tasks = {
            "gold": asyncio.create_task(
                collect_systemd_health(BOT_CONFIGS["oro"].service_name, BOT_CONFIGS["oro"].killswitch_flag)
            ),
            "btc": asyncio.create_task(
                collect_systemd_health(BOT_CONFIGS["btc"].service_name, BOT_CONFIGS["btc"].killswitch_flag)
            ),
            "deriv": asyncio.create_task(
                collect_systemd_health(BOT_CONFIGS["deriv"].service_name, BOT_CONFIGS["deriv"].killswitch_flag)
            ),
        }
        probe_tasks = {
            "gold": asyncio.to_thread(self._probe_gold_ro),
            "btc": asyncio.to_thread(self._probe_btc_ro),
            "deriv": asyncio.to_thread(self._probe_deriv_ro),
        }
        win_task = asyncio.create_task(self._check_windows_host())

        healths = {k: await t for k, t in health_tasks.items()}
        probes = {k: await t for k, t in probe_tasks.items()}
        win_ok, win_reason = await win_task

        # 2. Auto-reconcile expired/missing pending orders & desyncs BEFORE escalating alerts
        manual_paused = self.store.get_manual_paused()
        global_state = str(cp.get("global_state") or "RUNNING").upper()
        now_mono = time.monotonic()
        in_reconcile_grace = self._update_reconcile_grace_window(global_state, now_mono)
        reconcile_probes = {
            "gold": self._probe_gold_ro,
            "btc": self._probe_btc_ro,
            "deriv": self._probe_deriv_ro,
        }
        for eng in ("gold", "btc", "deriv"):
            p = probes[eng]
            if p.get("desync_reason") or int(p.get("expired_pending_count") or 0) > 0:
                changed = await self._auto_reconcile_desync(eng, p, now, grace_active=in_reconcile_grace)
                if changed:
                    probes[eng] = await asyncio.to_thread(reconcile_probes[eng])

        # 3. Update engine_heartbeats in control_plane.db
        for eng in ("gold", "btc", "deriv"):
            h = healths[eng]
            p = probes[eng]
            svc_active = h.active_state == "active"
            eng_enabled = bool(cp.get(f"{eng}_enabled", 1))
            is_paused = (
                global_state == "PAUSED"
                or not eng_enabled
                or manual_paused.get(eng, False)
                or bool(p.get("paused"))
            )
            status_label = "RUNNING" if svc_active else h.active_state.upper()
            if is_paused and svc_active:
                status_label = "PAUSED"
            self.store.upsert_heartbeat(
                engine=eng,
                pid=h.pid,
                last_heartbeat_ts=p.get("heartbeat_ts") or now,
                loop_latency_ms=p.get("mt5_latency_ms"),
                floating_pnl_usd=p.get("floating_pnl_usd", 0.0),
                daily_realized_pnl_usd=p.get("daily_realized_pnl_usd", 0.0),
                open_positions=p.get("open_positions", 0),
                pending_orders=p.get("pending_orders", 0),
                status=status_label,
                meta={
                    "systemd_state": h.active_state,
                    "sub_state": h.sub_state,
                    "killswitch_flag": h.killswitch_active,
                    "paused_flag": bool(is_paused),
                    "mt5_ts": p.get("mt5_ts"),
                    "mt5_latency_ms": p.get("mt5_latency_ms"),
                    "db_error": p.get("db_error"),
                },
            )

        # 4. Collect detected anomalies for this cycle
        detected: list[dict[str, str]] = []
        self._detect_systemd_anomalies(healths, cp, detected)
        self._detect_db_anomalies(probes, detected)
        if not in_reconcile_grace:
            self._detect_desync_anomalies(probes, now, detected)
        self._detect_reject_loop_anomalies(probes, detected)
        self._detect_feed_stale_anomalies(healths, probes, cp, manual_paused, now, detected)
        await self._audit_duplicate_exposure_guard(probes, cp, detected)

        # 5. Supervise MT5 Bridge / Windows 11 / Tailscale + Auto-Pause / Auto-Heal
        await self._supervise_mt5_bridge(
            cp,
            healths,
            probes,
            win_ok,
            win_reason,
            now,
            detected,
            manual_paused=manual_paused,
        )

        # 6. Evaluate Drawdown Guard (Aggregated + Per-Engine)
        cp = self.store.get_control_plane()
        await self._evaluate_drawdown_guard(cp, detected)

        # 7. Persist anomalies & emit anti-spam Telegram notifications
        active_fps: set[str] = set()
        for item in detected:
            active_fps.add(item["fingerprint"])
            anom, event_type = self.store.upsert_anomaly(**item)
            if event_type in {"NEW", "ESCALATED"}:
                await self.telegram.notify_anomaly_event(anom, event_type)

        # Also dispatch any externally ingested bot_event anomalies (from :8091/api/orchestrator/events)
        for ext_anom in self.store.pop_pending_notify_anomalies():
            ext_code = str(ext_anom.get("code") or "").upper()
            ext_eng = str(ext_anom.get("engine") or "").lower()
            ext_paused = (
                str(cp.get("global_state") or "").upper() == "PAUSED"
                or (ext_eng in {"btc", "gold", "deriv"} and not bool(cp.get(f"{ext_eng}_enabled", 1)))
            )
            if ext_paused and ext_code in {"MT5_OFFLINE", "MT5_BRIDGE_OFFLINE", "FEED_STALE", "MT5_LATENCY_HIGH"}:
                continue
            await self.telegram.notify_anomaly_event(ext_anom, "NEW")

        cp_after = self.store.get_control_plane()
        preserve_codes = {"CIRCUIT_BREAKER"}
        if str(cp_after.get("global_state") or "").upper() == "MT5_OFFLINE":
            preserve_codes.add("MT5_BRIDGE_OFFLINE")
        resolved_list = self.store.resolve_absent_anomalies(
            active_fps,
            preserve_codes=preserve_codes,
        )
        for res_anom in resolved_list:
            await self.telegram.notify_anomaly_event(res_anom, "RESOLVED")

        return self.store.get_health_payload()

    # ------------------------------------------------------------------
    # Read-only DB Probes (strictly URI ?mode=ro + PRAGMA query_only=ON)
    # ------------------------------------------------------------------

    def _probe_btc_ro(self) -> dict[str, Any]:
        db_path = BOT_CONFIGS["btc"].db_path
        now = time.time()
        out: dict[str, Any] = {
            "engine": "btc",
            "db_error": None,
            "wal_bloat": False,
            "daily_realized_pnl_usd": 0.0,
            "floating_pnl_usd": 0.0,
            "open_positions": 0,
            "pending_orders": 0,
            "mt5_ts": None,
            "mt5_latency_ms": None,
            "stale_queue_count": 0,
            "recent_rejects": 0,
            "desync_reason": None,
            "expired_pending_count": 0,
            "feed_age_sec": None,
            "paused": False,
            "heartbeat_ts": None,
        }
        wal = db_path.parent / f"{db_path.name}-wal"
        if wal.exists() and wal.stat().st_size > _WAL_BLOAT_BYTES:
            out["wal_bloat"] = True

        try:
            conn = open_sqlite_ro(db_path)
            try:
                settings = {
                    r["key"]: r["value"]
                    for r in conn.execute("SELECT key, value FROM runtime_settings").fetchall()
                }
                today_prefix = dt.datetime.now(tz=dt.timezone.utc).strftime("%Y-%m-%d")
                agg = conn.execute(
                    """
                    SELECT COALESCE(SUM(CASE WHEN substr(closed_at, 1, 10) = ?
                           THEN COALESCE(net_pnl, pnl_usd, 0.0) ELSE 0.0 END), 0.0) AS daily_pnl
                    FROM closed_trades
                    """,
                    (today_prefix,),
                ).fetchone()
                active_rows = conn.execute("SELECT id, opened_at FROM active_position").fetchall()
                armed_rows = conn.execute(
                    "SELECT id, created_at, expires_at, status FROM armed_orders WHERE UPPER(COALESCE(status, '')) NOT IN ('CANCELLED', 'EXPIRED', 'FILLED')"
                ).fetchall()
                queue_rows = conn.execute(
                    """
                    SELECT id, action, status, ticket, retcode, created_at, updated_at
                    FROM mt5_queue
                    ORDER BY id DESC
                    LIMIT 40
                    """
                ).fetchall()
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as exc:
            out["db_error"] = str(exc)
            return out

        out["daily_realized_pnl_usd"] = round(float(agg["daily_pnl"] or 0.0) if agg else 0.0, 2)
        out["paused"] = str(settings.get("trading_paused", "0")) == "1"

        mt5_tel: dict[str, Any] = {}
        if settings.get("mt5_telemetry_json"):
            try:
                mt5_tel = json.loads(settings["mt5_telemetry_json"])
            except json.JSONDecodeError:
                mt5_tel = {}

        mt5_ts = float(mt5_tel["ts"]) if mt5_tel.get("ts") else None
        out["mt5_ts"] = mt5_ts
        out["heartbeat_ts"] = mt5_ts
        out["floating_pnl_usd"] = round(float(mt5_tel.get("pos_profit") or 0.0), 2)
        has_mt5_pos = bool(mt5_tel.get("has_position"))
        has_mt5_pend = bool(mt5_tel.get("has_pending"))
        out["open_positions"] = len(active_rows) + (1 if has_mt5_pos and not active_rows else 0)
        out["pending_orders"] = len(armed_rows) + (1 if has_mt5_pend and not armed_rows else 0)

        mt5_pos_list = mt5_tel.get("positions") if isinstance(mt5_tel.get("positions"), list) else mt5_tel.get("open_positions")
        mt5_ord_list = mt5_tel.get("orders") if isinstance(mt5_tel.get("orders"), list) else mt5_tel.get("pending_orders")
        btc_db_cnt = len(active_rows) + len(armed_rows)
        btc_mt5_pos_cnt = (
            sum(
                1
                for item in mt5_pos_list
                if isinstance(item, dict) and str(item.get("symbol") or "BTCUSD").strip().upper() in {"", "BTCUSD", "BTCUSDT"}
            )
            if isinstance(mt5_pos_list, list)
            else (1 if has_mt5_pos else 0)
        )
        btc_mt5_ord_cnt = (
            sum(
                1
                for item in mt5_ord_list
                if isinstance(item, dict) and str(item.get("symbol") or "BTCUSD").strip().upper() in {"", "BTCUSD", "BTCUSDT"}
            )
            if isinstance(mt5_ord_list, list)
            else (1 if has_mt5_pend else 0)
        )
        btc_total_exp = max(btc_db_cnt, btc_mt5_pos_cnt + btc_mt5_ord_cnt)
        out["symbol_exposure_counts"] = {"BTCUSD": btc_total_exp} if btc_total_exp > 0 else {}

        latencies: list[float] = []
        stale_q = 0
        recent_rejects = 0
        for r in queue_rows:
            st = (r["status"] or "").upper()
            act = (r["action"] or "").upper()
            ticket = str(r["ticket"] or "").strip()
            has_ticket = bool(ticket and ticket != "0")
            c_at = float(r["created_at"]) if r["created_at"] else None
            u_at = float(r["updated_at"]) if r["updated_at"] else None

            if c_at and u_at and u_at >= c_at and st == "OK" and act != "CANCEL_LIMIT":
                diff_ms = (u_at - c_at) * 1000.0
                if diff_ms <= 60_000.0:
                    latencies.append(round(diff_ms, 1))

            if st in {"QUEUED", "PENDING"} and not has_ticket and c_at and (now - c_at) > _STALE_QUEUE_SEC:
                stale_q += 1

            err_ts = u_at or c_at
            if ("ERROR" in st or (r["retcode"] not in (None, 0, 10008, 10009))) and err_ts and (now - err_ts) <= _RECENT_ERROR_WINDOW_SEC:
                recent_rejects += 1

        out["mt5_latency_ms"] = latencies[0] if latencies else None
        out["stale_queue_count"] = stale_q
        out["recent_rejects"] = recent_rejects

        # Desync & expired pending check: Python active_position / armed_orders vs MT5
        expired_pend = 0
        for ar in armed_rows:
            exp_at = float(ar["expires_at"]) if ar["expires_at"] else None
            c_ep = float(ar["created_at"]) if ar["created_at"] else None
            if exp_at and now > exp_at:
                expired_pend += 1
            elif mt5_ts and (now - mt5_ts) <= MT5_TELEMETRY_STALE_SEC and not has_mt5_pend:
                if c_ep is None or (now - c_ep) > _DESYNC_GRACE_SEC:
                    expired_pend += 1
        out["expired_pending_count"] = expired_pend

        if mt5_ts and (now - mt5_ts) <= MT5_TELEMETRY_STALE_SEC:
            old_active = False
            for r in active_rows:
                opened_ep = _parse_iso_epoch(r["opened_at"])
                if opened_ep is None or (now - opened_ep) > _BTC_OPEN_GRACE_SEC:
                    old_active = True
            if old_active and not has_mt5_pos:
                out["desync_reason"] = "Python tiene active_position abierta pero MT5 reporta has_position=false"
            elif has_mt5_pos and not active_rows and (now - mt5_ts) < 15.0:
                out["desync_reason"] = "MT5 reporta posicion abierta sin registro en active_position de Python"
            elif expired_pend > 0 and not out["desync_reason"]:
                out["desync_reason"] = f"{expired_pend} orden(es) armada(s) expirada(s) o inexistente(s) en MT5"

        log_path = BOT_CONFIGS["btc"].log_path
        if log_path and log_path.is_file():
            out["feed_age_sec"] = round(max(0.0, now - log_path.stat().st_mtime), 1)
        elif mt5_ts:
            out["feed_age_sec"] = round(max(0.0, now - mt5_ts), 1)

        return out

    def _probe_deriv_ro(self) -> dict[str, Any]:
        db_path = BOT_CONFIGS["deriv"].db_path
        now = time.time()
        out: dict[str, Any] = {
            "engine": "deriv",
            "db_error": None,
            "wal_bloat": False,
            "daily_realized_pnl_usd": 0.0,
            "floating_pnl_usd": 0.0,
            "open_positions": 0,
            "pending_orders": 0,
            "mt5_ts": None,
            "mt5_latency_ms": None,
            "stale_queue_count": 0,
            "recent_rejects": 0,
            "desync_reason": None,
            "expired_pending_count": 0,
            "feed_age_sec": None,
            "paused": False,
            "heartbeat_ts": None,
            "mt5_auto": True,
        }
        wal = db_path.parent / f"{db_path.name}-wal"
        if wal.exists() and wal.stat().st_size > _WAL_BLOAT_BYTES:
            out["wal_bloat"] = True

        try:
            conn = open_sqlite_ro(db_path)
            try:
                settings = {
                    r["key"]: r["value"]
                    for r in conn.execute("SELECT key, value FROM bot_settings").fetchall()
                }
                setups = conn.execute(
                    "SELECT id, symbol, status, ticket, created_at FROM pending_setups WHERE UPPER(COALESCE(status,'')) IN ('PENDING', 'TRIGGERED', 'FILLED')"
                ).fetchall()
                queue_rows = conn.execute(
                    "SELECT id, action, status, ticket, created_at FROM mt5_queue ORDER BY id DESC LIMIT 40"
                ).fetchall()
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as exc:
            out["db_error"] = str(exc)
            return out

        out["paused"] = str(settings.get("trading_paused", "0")) == "1"
        out["mt5_auto"] = str(settings.get("mt5_auto", "1")) == "1"

        mt5_tel: dict[str, Any] = {}
        if settings.get("mt5_telemetry_json"):
            try:
                mt5_tel = json.loads(settings["mt5_telemetry_json"])
            except json.JSONDecodeError:
                mt5_tel = {}

        tel_updated = settings.get("mt5_telemetry_updated_at")
        mt5_ts: float | None = None
        if tel_updated:
            try:
                mt5_ts = float(tel_updated)
            except ValueError:
                mt5_ts = None
        if mt5_ts is None:
            for p in (wal, db_path):
                if p.exists():
                    mt5_ts = max(mt5_ts or 0.0, p.stat().st_mtime)

        out["mt5_ts"] = mt5_ts
        out["heartbeat_ts"] = mt5_ts
        out["floating_pnl_usd"] = round(float(mt5_tel.get("floating_pnl_usd") or 0.0), 2)
        # Note: Deriv telemetry tracks cumulative realized_pnl_usd; avoid double-counting historical days unless separated
        out["daily_realized_pnl_usd"] = 0.0

        triggered_rows = [r for r in setups if (r["status"] or "").upper() in {"TRIGGERED", "FILLED"}]
        pending_rows = [r for r in setups if (r["status"] or "").upper() == "PENDING"]
        raw_open_pos = mt5_tel.get("open_positions")
        mt5_open_pos = len(raw_open_pos) if isinstance(raw_open_pos, list) else int(raw_open_pos or 0)
        out["open_positions"] = max(mt5_open_pos, len(triggered_rows))
        out["pending_orders"] = len(pending_rows)

        db_sym_counts: dict[str, int] = {}
        for r in setups:
            s_u = str(r["symbol"] or "").strip().upper()
            if s_u:
                db_sym_counts[s_u] = db_sym_counts.get(s_u, 0) + 1

        mt5_pos_items = (
            raw_open_pos
            if isinstance(raw_open_pos, list)
            else (mt5_tel.get("open_positions_list") if isinstance(mt5_tel.get("open_positions_list"), list) else mt5_tel.get("positions"))
        )
        mt5_ord_items = (
            mt5_tel.get("pending_orders")
            if isinstance(mt5_tel.get("pending_orders"), list)
            else (mt5_tel.get("pending_orders_list") if isinstance(mt5_tel.get("pending_orders_list"), list) else mt5_tel.get("orders"))
        )
        mt5_sym_counts: dict[str, int] = {}
        for lst in (mt5_pos_items, mt5_ord_items):
            if not isinstance(lst, list):
                continue
            for item in lst:
                if not isinstance(item, dict):
                    continue
                s_u = str(item.get("symbol") or "").strip().upper()
                if s_u:
                    mt5_sym_counts[s_u] = mt5_sym_counts.get(s_u, 0) + 1
        out["symbol_exposure_counts"] = {
            s_u: max(db_sym_counts.get(s_u, 0), mt5_sym_counts.get(s_u, 0))
            for s_u in (set(db_sym_counts) | set(mt5_sym_counts))
        }

        stale_q = 0
        recent_rejects = 0
        max_stale_ms: float | None = None
        for r in queue_rows:
            st = (r["status"] or "").upper()
            ticket = str(r["ticket"] or "").strip()
            has_ticket = bool(ticket and ticket != "0")
            c_at = float(r["created_at"]) if r["created_at"] else None
            if st in {"QUEUED", "PENDING"} and not has_ticket and c_at:
                age_sec = now - c_at
                if age_sec > _STALE_QUEUE_SEC:
                    stale_q += 1
                    age_ms = round(age_sec * 1000.0, 1)
                    if max_stale_ms is None or age_ms > max_stale_ms:
                        max_stale_ms = age_ms
            if st.startswith("ERROR") and st not in {"ERROR_PENDING_NOT_FILLED", "ERROR_NOT_IMPROVED"} and c_at and (now - c_at) <= _RECENT_ERROR_WINDOW_SEC:
                recent_rejects += 1

        out["mt5_latency_ms"] = max_stale_ms
        out["stale_queue_count"] = stale_q
        out["recent_rejects"] = recent_rejects

        expired_deriv_pend = sum(
            1 for r in pending_rows if r["created_at"] and (now - float(r["created_at"])) > 5400.0
        )
        out["expired_pending_count"] = expired_deriv_pend

        if mt5_ts and (now - mt5_ts) <= MT5_TELEMETRY_STALE_SEC and "open_positions" in mt5_tel:
            old_triggered = [
                r for r in triggered_rows if not r["created_at"] or (now - float(r["created_at"])) > _DESYNC_GRACE_SEC
            ]
            if old_triggered and mt5_open_pos == 0:
                out["desync_reason"] = f"{len(old_triggered)} setup(s) TRIGGERED en pending_setups pero MT5 open_positions=0"
        if expired_deriv_pend > 0 and not out["desync_reason"]:
            out["desync_reason"] = f"{expired_deriv_pend} setup(s) PENDING expirado(s) (>90m) en pending_setups"

        if mt5_ts:
            out["feed_age_sec"] = round(max(0.0, now - mt5_ts), 1)

        return out

    def _probe_gold_ro(self) -> dict[str, Any]:
        db_path = BOT_CONFIGS["oro"].db_path
        now = time.time()
        out: dict[str, Any] = {
            "engine": "gold",
            "db_error": None,
            "wal_bloat": False,
            "daily_realized_pnl_usd": 0.0,
            "floating_pnl_usd": 0.0,
            "open_positions": 0,
            "pending_orders": 0,
            "mt5_ts": None,
            "mt5_latency_ms": None,
            "stale_queue_count": 0,
            "recent_rejects": 0,
            "desync_reason": None,
            "expired_pending_count": 0,
            "feed_age_sec": None,
            "paused": False,
            "heartbeat_ts": None,
        }
        wal = db_path.parent / f"{db_path.name}-wal"
        if wal.exists() and wal.stat().st_size > _WAL_BLOAT_BYTES:
            out["wal_bloat"] = True

        try:
            conn = open_sqlite_ro(db_path)
            try:
                flags = {
                    r["key"]: r["value"]
                    for r in conn.execute("SELECT key, value FROM system_flags").fetchall()
                }
                today_prefix = dt.datetime.now(tz=dt.timezone.utc).strftime("%Y-%m-%d")
                trade_cols = {r["name"] for r in conn.execute("PRAGMA table_info(trades)").fetchall()}
                sym_expr = "symbol" if "symbol" in trade_cols else "'XAUUSD' AS symbol"
                trades = conn.execute(
                    f"SELECT id, {sym_expr}, status, pnl_usd, closed_at, created_at, placed_at FROM trades"
                ).fetchall()
                cmd_rows = conn.execute(
                    "SELECT id, status, error_msg, created_at FROM mt5_commands ORDER BY id DESC LIMIT 20"
                ).fetchall()
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as exc:
            out["db_error"] = str(exc)
            return out

        out["paused"] = str(flags.get("paused", "0")) == "1"

        open_statuses = {"OPEN", "ACTIVE", "TRIGGERED", "FILLED", "RUNNING"}
        pend_statuses = {"SIGNAL_SENT", "PENDING", "PLACED", "QUEUED", "ARMED"}
        closed_statuses = {"CLOSED", "WON", "LOST", "TP_HIT", "SL_HIT", "BE_CLOSED"}

        daily_realized = 0.0
        open_cnt = 0
        pend_cnt = 0
        expired_gold_pend = 0
        latencies: list[float] = []
        gold_sym_counts: dict[str, int] = {}
        for t in trades:
            st = (t["status"] or "").upper()
            t_sym = str((t["symbol"] if "symbol" in t.keys() else None) or "XAUUSD").strip().upper() or "XAUUSD"
            if st in open_statuses:
                open_cnt += 1
                gold_sym_counts[t_sym] = gold_sym_counts.get(t_sym, 0) + 1
            elif st in pend_statuses:
                pend_cnt += 1
                if st in {"PENDING_PLACED", "PENDING", "PLACED", "QUEUED", "ARMED"}:
                    gold_sym_counts[t_sym] = gold_sym_counts.get(t_sym, 0) + 1
                p_ep = _parse_iso_epoch(t["placed_at"] or t["created_at"])
                if p_ep and (now - p_ep) > 4500.0:
                    expired_gold_pend += 1
            elif st == "CANCEL_REQUIRED":
                gold_sym_counts[t_sym] = gold_sym_counts.get(t_sym, 0) + 1
            if (st in closed_statuses or t["closed_at"]) and (t["closed_at"] or "").startswith(today_prefix):
                daily_realized += float(t["pnl_usd"] or 0.0)
            c_ep = _parse_iso_epoch(t["created_at"])
            p_ep = _parse_iso_epoch(t["placed_at"])
            if c_ep and p_ep and p_ep >= c_ep:
                latencies.append(round((p_ep - c_ep) * 1000.0, 1))
        out["symbol_exposure_counts"] = gold_sym_counts

        out["expired_pending_count"] = expired_gold_pend
        if expired_gold_pend > 0:
            out["desync_reason"] = f"{expired_gold_pend} orden(es) PENDING_PLACED expirada(s) (>75m) en gold_trades.db"

        recent_rejects = 0
        for c in cmd_rows:
            st = (c["status"] or "").upper()
            c_ep = _parse_iso_epoch(c["created_at"])
            if ("ERROR" in st or c["error_msg"]) and c_ep and (now - c_ep) <= _RECENT_ERROR_WINDOW_SEC:
                recent_rejects += 1

        out["daily_realized_pnl_usd"] = round(daily_realized, 2)
        out["open_positions"] = open_cnt
        out["pending_orders"] = pend_cnt
        out["mt5_latency_ms"] = latencies[-1] if latencies else None
        out["recent_rejects"] = recent_rejects

        hb_row = self.store.get_heartbeats().get("gold") or {}
        hb_meta = hb_row.get("meta") if isinstance(hb_row.get("meta"), dict) else {}
        proc_hb_raw = hb_meta.get("process_heartbeat_ts") or hb_row.get("last_heartbeat_ts")
        mt5_ts_raw = hb_meta.get("mt5_ts")
        last_tick_raw = hb_meta.get("last_tick_ts")
        last_candle_raw = hb_meta.get("last_candle_ts")

        proc_hb_ts = float(proc_hb_raw) if proc_hb_raw else None
        mt5_ts_val = float(mt5_ts_raw) if mt5_ts_raw else None
        last_tick_ts = float(last_tick_raw) if last_tick_raw else None
        last_candle_ts = float(last_candle_raw) if last_candle_raw else None

        out["process_heartbeat_ts"] = proc_hb_ts
        out["process_hb_age_sec"] = round(max(0.0, now - proc_hb_ts), 1) if proc_hb_ts else None
        out["mt5_ts"] = mt5_ts_val
        out["mt5_online"] = hb_meta.get("mt5_online")
        out["last_tick_ts"] = last_tick_ts
        out["last_candle_ts"] = last_candle_ts
        # Keep active process heartbeat separate from log/candle mtime
        out["heartbeat_ts"] = proc_hb_ts or mt5_ts_val

        feed_candidates = [t for t in (last_tick_ts, last_candle_ts) if t is not None]
        if feed_candidates:
            out["feed_age_sec"] = round(max(0.0, now - max(feed_candidates)), 1)
        elif mt5_ts_val is not None:
            out["feed_age_sec"] = round(max(0.0, now - mt5_ts_val), 1)
        else:
            log_path = BOT_CONFIGS["oro"].log_path
            if log_path and log_path.is_file():
                out["feed_age_sec"] = round(max(0.0, now - log_path.stat().st_mtime), 1)

        return out

    async def _check_windows_host(self) -> tuple[bool, str | None]:
        if not MT5_WINDOWS_HOST:
            return True, None
        host = MT5_WINDOWS_HOST
        port: int | None = None
        if ":" in host and not host.startswith("["):
            h_part, p_part = host.rsplit(":", 1)
            if p_part.isdigit():
                host = h_part
                port = int(p_part)

        timeout_sec = max(1.0, float(MT5_HEALTHCHECK_TIMEOUT_SEC))
        if port is not None:
            try:
                _reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(host, port),
                    timeout=timeout_sec,
                )
                writer.close()
                await writer.wait_closed()
                return True, None
            except Exception as exc:
                return False, f"TCP {host}:{port} unreachable ({exc})"

        wait_sec = str(max(1, int(math.ceil(timeout_sec))))
        try:
            proc = await asyncio.create_subprocess_exec(
                "ping", "-c", "1", "-W", wait_sec, host,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.communicate(), timeout=timeout_sec + 0.5)
            if proc.returncode == 0:
                return True, None
            return False, f"Host Tailscale/Windows {host} no responde a ping"
        except Exception as exc:
            return False, f"Ping error hacia {host}: {exc}"

    # ------------------------------------------------------------------
    # Anomaly Detectors
    # ------------------------------------------------------------------

    def _detect_systemd_anomalies(
        self,
        healths: dict[str, Any],
        cp: dict[str, Any],
        out: list[dict[str, str]],
    ) -> None:
        global_state = str(cp.get("global_state") or "RUNNING").upper()
        for eng, h in healths.items():
            if h.active_state != "active":
                note = "Detenido por KILL_SWITCH/orquestador" if global_state == "KILL_SWITCH" else f"Estado systemd={h.active_state}/{h.sub_state}"
                out.append(
                    {
                        "fingerprint": f"SYSTEMD_DOWN:{eng}",
                        "engine": eng,
                        "severity": "CRITICAL",
                        "code": "SYSTEMD_DOWN",
                        "title": f"Servicio {h.service_name} inactivo ({h.active_state})",
                        "root_cause": f"{note}. El proceso de {eng.upper()} no está ejecutándose.",
                        "suggested_action": f"Revisar logs de {h.service_name} y ejecutar /reconcile o reiniciar el servicio.",
                    }
                )

    def _detect_db_anomalies(self, probes: dict[str, dict[str, Any]], out: list[dict[str, str]]) -> None:
        for eng, p in probes.items():
            if p.get("db_error"):
                out.append(
                    {
                        "fingerprint": f"SQLITE_LOCK:{eng}",
                        "engine": eng,
                        "severity": "CRITICAL",
                        "code": "SQLITE_LOCK",
                        "title": f"Fallo de lectura SQLite en {eng.upper()}",
                        "root_cause": f"Error al leer DB en modo RO: {p['db_error']}",
                        "suggested_action": "Verificar permisos, bloqueo de archivo WAL o reiniciar el motor afectado.",
                    }
                )
            elif p.get("wal_bloat"):
                out.append(
                    {
                        "fingerprint": f"SQLITE_LOCK:{eng}:WAL",
                        "engine": eng,
                        "severity": "WARN",
                        "code": "SQLITE_LOCK",
                        "title": f"WAL checkpoint bloqueado en {eng.upper()}",
                        "root_cause": "El archivo -wal supera 64 MB, indicando lectores largos o checkpoint pendiente.",
                        "suggested_action": "Verificar procesos con conexiones abiertas a SQLite y ejecutar PRAGMA wal_checkpoint(PASSIVE).",
                    }
                )

    def _detect_desync_anomalies(
        self,
        probes: dict[str, dict[str, Any]],
        _now: float,
        out: list[dict[str, str]],
    ) -> None:
        for eng, p in probes.items():
            if p.get("desync_reason"):
                out.append(
                    {
                        "fingerprint": f"ORDER_DESYNC:{eng}",
                        "engine": eng,
                        "severity": "WARN",
                        "code": "ORDER_DESYNC",
                        "title": f"Desincronización de órdenes/posiciones en {eng.upper()}",
                        "root_cause": str(p["desync_reason"]),
                        "suggested_action": "Ejecutar /reconcile para limpiar órdenes huérfanas y resincronizar estado con MT5.",
                    }
                )

    def _detect_reject_loop_anomalies(self, probes: dict[str, dict[str, Any]], out: list[dict[str, str]]) -> None:
        for eng, p in probes.items():
            rej = int(p.get("recent_rejects") or 0)
            if rej >= 3:
                out.append(
                    {
                        "fingerprint": f"BROKER_REJECT_LOOP:{eng}",
                        "engine": eng,
                        "severity": "CRITICAL",
                        "code": "BROKER_REJECT_LOOP",
                        "title": f"Loop de rechazos del broker en {eng.upper()} ({rej} errores/5m)",
                        "root_cause": f"Se detectaron {rej} comandos ERROR_* / retcode inválido en mt5_queue en los últimos 5 minutos (posible margen insuficiente, mercado cerrado o stops level).",
                        "suggested_action": "Pausar motor afectado, revisar margen libre y logs de mt5_queue antes de reanudar.",
                    }
                )

    def _detect_feed_stale_anomalies(
        self,
        healths: dict[str, Any],
        probes: dict[str, dict[str, Any]],
        cp: dict[str, Any],
        manual_paused: dict[str, bool],
        _now: float,
        out: list[dict[str, str]],
    ) -> None:
        global_state = str(cp.get("global_state") or "RUNNING").upper()
        if global_state == "PAUSED":
            return
        now_dt = dt.datetime.fromtimestamp(_now, tz=dt.timezone.utc)
        gold_open = _is_gold_market_open(now_dt)
        gold_rollover = _is_gold_rollover_window(now_dt)
        for eng, p in probes.items():
            if healths[eng].active_state != "active":
                continue
            if not bool(cp.get(f"{eng}_enabled", 1)) or manual_paused.get(eng, False) or p.get("paused"):
                continue
            if eng == "gold":
                if not gold_open:
                    continue
                proc_age = p.get("process_hb_age_sec")
                process_alive = proc_age is None or proc_age <= FEED_STALE_SEC
                if gold_rollover and process_alive:
                    continue
                if proc_age is not None and proc_age > FEED_STALE_SEC:
                    out.append(
                        {
                            "fingerprint": f"FEED_STALE:{eng}",
                            "engine": eng,
                            "severity": "WARN",
                            "code": "FEED_STALE",
                            "title": f"Heartbeat de proceso estancado en {eng.upper()} ({int(proc_age)}s)",
                            "root_cause": f"gold-bot activo en systemd pero sin heartbeat de proceso durante {int(proc_age)}s.",
                            "suggested_action": "Revisar si gold-bot está bloqueado o esperando respuesta del bridge MT5.",
                        }
                    )
                    continue
            age = p.get("feed_age_sec")
            if age is not None and age > FEED_STALE_SEC:
                out.append(
                    {
                        "fingerprint": f"FEED_STALE:{eng}",
                        "engine": eng,
                        "severity": "WARN",
                        "code": "FEED_STALE",
                        "title": f"Feed de datos/señales estancado en {eng.upper()} ({int(age)}s)",
                        "root_cause": f"Sin actualización de velas, telemetría o logs durante {int(age)}s en horario de mercado activo.",
                        "suggested_action": "Revisar conexión de datos del broker/exchange y logs del servicio.",
                    }
                )

    # ------------------------------------------------------------------
    # MT5 Bridge Supervision & Auto-Heal
    # ------------------------------------------------------------------

    async def _supervise_mt5_bridge(
        self,
        cp: dict[str, Any],
        healths: dict[str, Any],
        probes: dict[str, dict[str, Any]],
        win_ok: bool,
        win_reason: str | None,
        now: float,
        detected: list[dict[str, str]],
        *,
        manual_paused: dict[str, bool] | None = None,
    ) -> None:
        global_state = str(cp.get("global_state") or "RUNNING").upper()
        manual_map = manual_paused or {}
        if global_state == "PAUSED":
            # Smart silence: user paused manually before closing Windows/MT5.
            self._mt5_stable_cycles = 0
            self._mt5_fail_cycles = 0
            self._mt5_stable_since_mono = None
            return

        warn_ms = float(cp.get("mt5_latency_warn_ms") or 1200.0)
        crit_ms = float(cp.get("mt5_latency_crit_ms") or 5000.0)

        mt5_engines_active = [
            eng for eng in ("btc", "deriv", "gold")
            if healths[eng].active_state == "active"
            and bool(cp.get(f"{eng}_enabled", 1))
            and not manual_map.get(eng, False)
            and not probes[eng].get("paused")
        ]
        # If every MT5 engine is paused/disabled while global_state != MT5_OFFLINE, keep quiet
        if not mt5_engines_active and global_state != "MT5_OFFLINE":
            self._mt5_stable_cycles = 0
            self._mt5_fail_cycles = 0
            self._mt5_stable_since_mono = None
            return

        now_dt = dt.datetime.fromtimestamp(now, tz=dt.timezone.utc)
        gold_market_active = _is_gold_market_open(now_dt) and not _is_gold_rollover_window(now_dt)
        stale_reasons: list[str] = []
        high_lat_ms: float | None = None

        if not win_ok and win_reason and (mt5_engines_active or global_state == "MT5_OFFLINE"):
            stale_reasons.append(win_reason)

        check_engines = (
            [eng for eng in ("btc", "deriv", "gold") if healths[eng].active_state == "active" and not manual_map.get(eng, False)]
            if global_state == "MT5_OFFLINE"
            else mt5_engines_active
        )
        for eng in check_engines:
            p = probes[eng]
            if eng == "deriv" and not p.get("mt5_auto", True):
                continue
            mt5_ts = p.get("mt5_ts")
            if eng == "gold":
                # Only evaluate gold MT5 bridge freshness when gold has reported mt5_ts and market is active outside rollover
                if mt5_ts is None or not gold_market_active:
                    continue
            if mt5_ts is None or (now - mt5_ts) > MT5_TELEMETRY_STALE_SEC:
                age = int(now - mt5_ts) if mt5_ts else -1
                stale_reasons.append(f"{eng.upper()} sin telemetría MT5 ({age}s)")
            lat = p.get("mt5_latency_ms")
            if lat is not None:
                if lat >= crit_ms:
                    stale_reasons.append(f"{eng.upper()} latencia crítica MT5={lat:.0f}ms >= {crit_ms:.0f}ms")
                elif lat >= warn_ms:
                    high_lat_ms = max(high_lat_ms or 0.0, lat)

        if high_lat_ms is not None and not stale_reasons:
            detected.append(
                {
                    "fingerprint": "MT5_LATENCY_HIGH:bridge",
                    "engine": "bridge",
                    "severity": "WARN",
                    "code": "MT5_LATENCY_HIGH",
                    "title": f"Latencia elevada en puente MT5 ({high_lat_ms:.0f} ms)",
                    "root_cause": f"Tiempo de respuesta de cola MT5 supera umbral WARN ({warn_ms:.0f} ms).",
                    "suggested_action": "Monitorear enlace Tailscale hacia Windows 11 y EA en MetaTrader 5.",
                }
            )

        now_mono = time.monotonic()
        bridge_degraded = bool(stale_reasons) and (bool(check_engines) or not win_ok)
        if bridge_degraded:
            self._mt5_fail_cycles += 1
            self._mt5_stable_cycles = 0
            self._mt5_stable_since_mono = None
            reason_txt = "; ".join(stale_reasons)
            fail_threshold = max(1, int(MT5_FAIL_THRESHOLD))
            if global_state == "RUNNING" and self._mt5_fail_cycles < fail_threshold:
                logger.warning(
                    "Healthcheck MT5 degradado (%d/%d fallos consecutivos): %s",
                    self._mt5_fail_cycles,
                    fail_threshold,
                    reason_txt,
                )
                return

            detected.append(
                {
                    "fingerprint": "MT5_BRIDGE_OFFLINE:bridge",
                    "engine": "bridge",
                    "severity": "CRITICAL",
                    "code": "MT5_BRIDGE_OFFLINE",
                    "title": "Puente MT5 / Windows 11 fuera de línea o latencia crítica",
                    "root_cause": reason_txt,
                    "suggested_action": "Verificar terminal MT5 en Windows 11, EA bridge y túnel Tailscale. Auto-heal activo.",
                }
            )
            if global_state == "RUNNING":
                self.store.update_control_plane(
                    global_state="MT5_OFFLINE",
                    btc_enabled=0,
                    gold_enabled=0,
                    deriv_enabled=0,
                    state_reason=f"Auto-Pause MT5_OFFLINE: {reason_txt}",
                )
                for eng in ("btc", "gold", "deriv"):
                    self.store.enqueue_command(
                        target_engine=eng,
                        command="PAUSE",
                        payload={"reason": reason_txt},
                        issued_by="orchestrator:mt5_guard",
                        status="EXECUTED",
                        result_msg="Out-of-band pause por caída MT5",
                    )
                    await self._apply_out_of_band_pause(eng, cancel_pending=False, close_all=False, stop_gold=False)
            return

        # Connection healthy: reset consecutive failure counter
        self._mt5_fail_cycles = 0

        # Reconnect / Auto-Heal when MT5_OFFLINE recovers cleanly for >= MT5_STABLE_RESOLVE_SEC (default 20s)
        # and respects minimum cooldown (default 120s) between auto-heal executions.
        if global_state == "MT5_OFFLINE":
            if self._mt5_stable_since_mono is None:
                self._mt5_stable_since_mono = now_mono
            self._mt5_stable_cycles += 1
            stable_elapsed = now_mono - self._mt5_stable_since_mono
            if stable_elapsed < float(MT5_STABLE_RESOLVE_SEC):
                return
            if (
                self._last_auto_heal_mono is not None
                and (now_mono - self._last_auto_heal_mono) < float(MT5_AUTO_HEAL_COOLDOWN_SEC)
            ):
                return

            self._mt5_stable_cycles = 0
            self._mt5_stable_since_mono = None
            self._last_auto_heal_mono = now_mono
            self._reconcile_grace_until_mono = now_mono + _RECONCILE_GRACE_SEC
            self._prev_global_state = "RUNNING"
            await self._run_reconcile_cleanup(issued_by="orchestrator:auto_heal")
            resumed_engines: list[str] = []
            self.store.update_control_plane(
                global_state="RUNNING",
                btc_enabled=0 if manual_map.get("btc", False) else 1,
                gold_enabled=0 if manual_map.get("gold", False) else 1,
                deriv_enabled=0 if manual_map.get("deriv", False) else 1,
                state_reason=f"Auto-Heal: MT5 estable {int(round(stable_elapsed))}s tras reconciliación",
            )
            for eng in ("btc", "gold", "deriv"):
                if manual_map.get(eng, False):
                    continue
                resumed_engines.append(eng.upper())
                await self._apply_out_of_band_resume(eng, start_gold_if_stopped=False)
                self.store.enqueue_command(
                    target_engine=eng,
                    command="RESUME",
                    payload={"auto_heal": True},
                    issued_by="orchestrator:auto_heal",
                    status="EXECUTED",
                    result_msg="Restaurado tras auto-heal MT5",
                )
            await self.telegram.send_message(
                f"[AUTO-HEAL] Puente MT5 estable durante {int(round(stable_elapsed))}s. Órdenes huérfanas purgadas y motores restaurados ({', '.join(resumed_engines) or 'ninguno'})."
            )

    # ------------------------------------------------------------------
    # Drawdown Guard
    # ------------------------------------------------------------------

    async def _evaluate_drawdown_guard(
        self,
        cp: dict[str, Any],
        detected: list[dict[str, str]],
    ) -> None:
        risk = self.store.compute_aggregated_risk(cp)
        max_daily = risk["max_daily_dd_usd"]
        max_engine = risk["max_engine_dd_usd"]
        agg_dd = risk["daily_drawdown_usd"]

        breach_reason: str | None = None
        if max_daily > 0 and agg_dd >= max_daily:
            breach_reason = f"Drawdown diario agregado ${agg_dd:.2f} >= límite ${max_daily:.2f}"
        else:
            for eng, er in risk["per_engine"].items():
                if max_engine > 0 and er["drawdown_usd"] >= max_engine:
                    breach_reason = f"Drawdown diario {eng.upper()} ${er['drawdown_usd']:.2f} >= límite ${max_engine:.2f}"
                    break

        if not breach_reason:
            return

        detected.append(
            {
                "fingerprint": "CIRCUIT_BREAKER:drawdown",
                "engine": "all",
                "severity": "CRITICAL",
                "code": "CIRCUIT_BREAKER",
                "title": "CIRCUIT BREAKER activado por límite de Drawdown",
                "root_cause": breach_reason,
                "suggested_action": "Revisar exposición y ejecutar /reconcile antes de autorizar /resume_all.",
            }
        )

        if str(cp.get("global_state") or "").upper() != "KILL_SWITCH":
            await self._trigger_circuit_breaker(breach_reason, issued_by="orchestrator:drawdown_guard")

    async def _trigger_circuit_breaker(self, reason: str, issued_by: str) -> None:
        self.store.update_control_plane(
            global_state="KILL_SWITCH",
            btc_enabled=0,
            gold_enabled=0,
            deriv_enabled=0,
            state_reason=f"CIRCUIT_BREAKER: {reason}",
        )
        for eng in ("btc", "gold", "deriv"):
            self.store.enqueue_command(
                target_engine=eng,
                command="CANCEL_PENDING",
                payload={"circuit_breaker": True, "reason": reason},
                issued_by=issued_by,
                status="PENDING",
            )
            if EMERGENCY_CLOSE_POSITIONS:
                self.store.enqueue_command(
                    target_engine=eng,
                    command="CLOSE_ALL",
                    payload={"emergency": True, "reason": reason},
                    issued_by=issued_by,
                    status="PENDING",
                )
            await self._apply_out_of_band_pause(
                eng,
                cancel_pending=True,
                close_all=EMERGENCY_CLOSE_POSITIONS,
                stop_gold=True,
            )
        await self.telegram.send_message(
            f"[CRITICAL · CIRCUIT BREAKER]\n{reason}\n"
            f"Todos los motores bloqueados (KILL_SWITCH). EMERGENCY_CLOSE_POSITIONS={EMERGENCY_CLOSE_POSITIONS}."
        )

    # ------------------------------------------------------------------
    # Out-of-Band Native Actions
    # ------------------------------------------------------------------

    async def _apply_out_of_band_pause(
        self,
        engine: str,
        *,
        cancel_pending: bool,
        close_all: bool,
        stop_gold: bool,
    ) -> list[str]:
        notes: list[str] = []
        norm = normalize_engine_name(engine)

        if norm == "gold":
            def _pause_gold() -> None:
                db = BOT_CONFIGS["oro"].db_path
                if not db.exists():
                    return
                conn = _open_bot_rw(db)
                try:
                    conn.execute(
                        "INSERT INTO system_flags (key, value) VALUES ('paused', '1') "
                        "ON CONFLICT(key) DO UPDATE SET value = '1'"
                    )
                    conn.commit()
                finally:
                    conn.close()

            try:
                await asyncio.to_thread(_pause_gold)
                notes.append("gold:system_flags.paused=1")
            except Exception as exc:
                notes.append(f"gold_db_err:{exc}")

            if stop_gold:
                ok, msg = await self._run_systemctl("stop", BOT_CONFIGS["oro"].service_name)
                notes.append(f"gold:systemctl_stop={'OK' if ok else msg}")

        elif norm == "btc":
            def _pause_btc() -> None:
                db = BOT_CONFIGS["btc"].db_path
                if not db.exists():
                    return
                now_ts = time.time()
                conn = _open_bot_rw(db)
                try:
                    conn.execute(
                        "INSERT INTO runtime_settings (key, value) VALUES ('trading_paused', '1') "
                        "ON CONFLICT(key) DO UPDATE SET value = '1'"
                    )
                    if cancel_pending:
                        row = conn.execute(
                            "SELECT value FROM runtime_settings WHERE key = 'mt5_telemetry_json'"
                        ).fetchone()
                        pend_ticket = ""
                        if row and row["value"]:
                            try:
                                tel = json.loads(row["value"])
                                pend_ticket = str(tel.get("pend_ticket") or "")
                            except json.JSONDecodeError:
                                pass
                        if pend_ticket and pend_ticket != "0":
                            conn.execute(
                                """
                                INSERT INTO mt5_queue (
                                    action, side, lots, sl_dist, tp_dist, limit_price, sl_price, tp_price,
                                    close_pct, expiry_ts, status, ticket, fill_price, retcode, created_at, updated_at
                                ) VALUES ('CANCEL_LIMIT', '', 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 'QUEUED', ?, 0.0, 0, ?, ?)
                                """,
                                (pend_ticket, now_ts, now_ts),
                            )
                    if close_all:
                        conn.execute(
                            """
                            INSERT INTO mt5_queue (
                                action, side, lots, sl_dist, tp_dist, limit_price, sl_price, tp_price,
                                close_pct, expiry_ts, status, ticket, fill_price, retcode, created_at, updated_at
                            ) VALUES ('CLOSE_ALL', '', 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0, 'QUEUED', '', 0.0, 0, ?, ?)
                            """,
                            (now_ts, now_ts),
                        )
                    conn.commit()
                finally:
                    conn.close()

            try:
                await asyncio.to_thread(_pause_btc)
                notes.append("btc:trading_paused=1")
            except Exception as exc:
                notes.append(f"btc_db_err:{exc}")

        elif norm == "deriv":
            def _pause_deriv() -> None:
                db = BOT_CONFIGS["deriv"].db_path
                if not db.exists():
                    return
                now_int = int(time.time())
                conn = _open_bot_rw(db)
                try:
                    conn.execute(
                        "INSERT INTO bot_settings (key, value) VALUES ('trading_paused', '1') "
                        "ON CONFLICT(key) DO UPDATE SET value = '1'"
                    )
                    if cancel_pending:
                        pend_rows = conn.execute(
                            "SELECT id, symbol, ticket, lots FROM pending_setups WHERE UPPER(COALESCE(status,'')) = 'PENDING'"
                        ).fetchall()
                        for pr in pend_rows:
                            tkt = str(pr["ticket"] or "").strip()
                            if tkt and tkt != "0":
                                conn.execute(
                                    """
                                    INSERT INTO mt5_queue (
                                        setup_id, action, symbol, status, ticket, created_at, lots
                                    ) VALUES (?, 'CANCEL', ?, 'QUEUED', ?, ?, ?)
                                    """,
                                    (pr["id"], pr["symbol"], tkt, now_int, float(pr["lots"] or 0.2)),
                                )
                    if close_all:
                        conn.execute(
                            """
                            INSERT INTO mt5_queue (
                                setup_id, action, symbol, status, ticket, created_at, lots
                            ) VALUES (NULL, 'CLOSE_ALL', 'ALL', 'QUEUED', '', ?, 0.0)
                            """,
                            (now_int,),
                        )
                    conn.commit()
                finally:
                    conn.close()

            try:
                await asyncio.to_thread(_pause_deriv)
                notes.append("deriv:trading_paused=1")
            except Exception as exc:
                notes.append(f"deriv_db_err:{exc}")

        return notes

    async def _apply_out_of_band_resume(self, engine: str, *, start_gold_if_stopped: bool) -> list[str]:
        notes: list[str] = []
        norm = normalize_engine_name(engine)

        if norm == "gold":
            def _resume_gold() -> None:
                db = BOT_CONFIGS["oro"].db_path
                if not db.exists():
                    return
                conn = _open_bot_rw(db)
                try:
                    conn.execute(
                        "INSERT INTO system_flags (key, value) VALUES ('paused', '0') "
                        "ON CONFLICT(key) DO UPDATE SET value = '0'"
                    )
                    conn.commit()
                finally:
                    conn.close()

            try:
                await asyncio.to_thread(_resume_gold)
                notes.append("gold:system_flags.paused=0")
            except Exception as exc:
                notes.append(f"gold_db_err:{exc}")

            if start_gold_if_stopped:
                BOT_CONFIGS["oro"].killswitch_flag.unlink(missing_ok=True)
                health = await collect_systemd_health(BOT_CONFIGS["oro"].service_name, BOT_CONFIGS["oro"].killswitch_flag)
                if health.active_state != "active":
                    ok, msg = await self._run_systemctl("start", BOT_CONFIGS["oro"].service_name)
                    notes.append(f"gold:systemctl_start={'OK' if ok else msg}")

        elif norm == "btc":
            def _resume_btc() -> None:
                db = BOT_CONFIGS["btc"].db_path
                if not db.exists():
                    return
                conn = _open_bot_rw(db)
                try:
                    conn.execute(
                        "INSERT INTO runtime_settings (key, value) VALUES ('trading_paused', '0') "
                        "ON CONFLICT(key) DO UPDATE SET value = '0'"
                    )
                    conn.commit()
                finally:
                    conn.close()

            try:
                await asyncio.to_thread(_resume_btc)
                notes.append("btc:trading_paused=0")
            except Exception as exc:
                notes.append(f"btc_db_err:{exc}")

        elif norm == "deriv":
            def _resume_deriv() -> None:
                db = BOT_CONFIGS["deriv"].db_path
                if not db.exists():
                    return
                conn = _open_bot_rw(db)
                try:
                    conn.execute(
                        "INSERT INTO bot_settings (key, value) VALUES ('trading_paused', '0') "
                        "ON CONFLICT(key) DO UPDATE SET value = '0'"
                    )
                    conn.commit()
                finally:
                    conn.close()

            try:
                await asyncio.to_thread(_resume_deriv)
                notes.append("deriv:trading_paused=0")
            except Exception as exc:
                notes.append(f"deriv_db_err:{exc}")

        return notes

    async def _pause_symbol_new_entries(self, engine: str, symbol: str, *, reason: str) -> None:
        """Pause new entries for a symbol when DUPLICATE_EXPOSURE_GUARD triggers."""
        norm = normalize_engine_name(engine)
        sym = str(symbol or "").strip().upper()
        if norm == "deriv":
            def _exclude_deriv_symbol() -> bool:
                db = BOT_CONFIGS["deriv"].db_path
                if not db.exists():
                    return False
                conn = _open_bot_rw(db)
                try:
                    row = conn.execute(
                        "SELECT value FROM bot_settings WHERE key = 'excluded_symbols'"
                    ).fetchone()
                    existing = {
                        s.strip().upper()
                        for s in str(row["value"] if row and row["value"] else "").split(",")
                        if s.strip()
                    }
                    if sym in existing:
                        return False
                    existing.add(sym)
                    cleaned = ",".join(sorted(existing))
                    conn.execute(
                        "INSERT INTO bot_settings (key, value) VALUES ('excluded_symbols', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (cleaned,),
                    )
                    conn.commit()
                    return True
                finally:
                    conn.close()

            try:
                changed = await asyncio.to_thread(_exclude_deriv_symbol)
                if changed:
                    logger.critical("DUPLICATE_EXPOSURE_GUARD paused new entries for %s in DERIV (%s)", sym, reason)
                    self.store.enqueue_command(
                        target_engine="deriv",
                        command="PAUSE_SYMBOL",
                        payload={"symbol": sym, "reason": reason},
                        issued_by="orchestrator:duplicate_exposure_guard",
                        status="EXECUTED",
                        result_msg=f"Símbolo {sym} excluido de nuevas entradas",
                    )
            except Exception as exc:
                logger.warning("Failed to exclude symbol %s in deriv: %s", sym, exc)
            return

        if norm in {"gold", "btc"}:
            cp = self.store.get_control_plane()
            if bool(cp.get(f"{norm}_enabled", 1)):
                self.store.set_engine_enabled(
                    norm,
                    False,
                    state_reason=f"DUPLICATE_EXPOSURE_GUARD ({sym}): {reason}",
                )
                self.store.enqueue_command(
                    target_engine=norm,
                    command="PAUSE",
                    payload={"symbol": sym, "reason": reason, "guard": "DUPLICATE_EXPOSURE_GUARD"},
                    issued_by="orchestrator:duplicate_exposure_guard",
                    status="EXECUTED",
                    result_msg=f"Nuevas entradas pausadas para {sym} en {norm.upper()}",
                )
                logger.critical(
                    "DUPLICATE_EXPOSURE_GUARD disabled new entries for %s (%s): %s",
                    norm.upper(),
                    sym,
                    reason,
                )

    async def _audit_duplicate_exposure_guard(
        self,
        probes: dict[str, dict[str, Any]],
        cp: dict[str, Any],
        detected: list[dict[str, str]],
    ) -> None:
        """Audit whether any engine reports >1 active position/order in the same symbol."""
        for eng in ("deriv", "gold", "btc"):
            counts = probes.get(eng, {}).get("symbol_exposure_counts") or {}
            if not isinstance(counts, dict):
                continue
            for sym, raw_cnt in counts.items():
                cnt = int(raw_cnt or 0)
                if cnt <= 1:
                    continue
                reason = f"{eng.upper()} reporta {cnt} posiciones/órdenes activas en {sym} (>1)"
                detected.append(
                    {
                        "fingerprint": f"DUPLICATE_EXPOSURE_GUARD:{eng}:{sym}",
                        "engine": eng,
                        "severity": "CRITICAL",
                        "code": "DUPLICATE_EXPOSURE_GUARD",
                        "title": f"Exposición duplicada detectada en {eng.upper()} ({sym}: {cnt} activas)",
                        "root_cause": reason,
                        "suggested_action": f"Nuevas entradas pausadas en {sym}. Revisar MT5 y ejecutar /reconcile.",
                    }
                )
                await self._pause_symbol_new_entries(eng, sym, reason=reason)

    async def _auto_reconcile_desync(
        self,
        engine: str,
        probe: dict[str, Any],
        now: float,
        *,
        grace_active: bool = False,
    ) -> bool:
        """Auto-sync expired or missing pending orders with MT5 before escalating ORDER_DESYNC."""
        norm = normalize_engine_name(engine)
        notes: list[str] = []

        def _sync_btc() -> None:
            btc_db = BOT_CONFIGS["btc"].db_path
            if not btc_db.exists():
                return
            conn = _open_bot_rw(btc_db)
            try:
                mt5_row = conn.execute(
                    "SELECT value FROM runtime_settings WHERE key = 'mt5_telemetry_json'"
                ).fetchone()
                mt5_tel: dict[str, Any] = {}
                if mt5_row and mt5_row["value"]:
                    try:
                        mt5_tel = json.loads(mt5_row["value"])
                    except json.JSONDecodeError:
                        mt5_tel = {}
                mt5_ts = float(mt5_tel.get("ts") or 0.0)
                mt5_fresh = mt5_ts > 0.0 and (now - mt5_ts) <= MT5_TELEMETRY_STALE_SEC
                has_mt5_pend = bool(mt5_tel.get("has_pending"))

                # Expire armed_orders whose TTL elapsed or that do not exist in MT5 when telemetry is fresh
                armed_rows = conn.execute(
                    "SELECT id, created_at, expires_at FROM armed_orders WHERE UPPER(COALESCE(status, '')) NOT IN ('CANCELLED', 'EXPIRED', 'FILLED')"
                ).fetchall()
                expired_ids: list[int] = []
                for ar in armed_rows:
                    exp_at = float(ar["expires_at"]) if ar["expires_at"] else None
                    c_ep = float(ar["created_at"]) if ar["created_at"] else None
                    if exp_at and now > exp_at:
                        expired_ids.append(int(ar["id"]))
                    elif not grace_active and mt5_fresh and not has_mt5_pend and (c_ep is None or (now - c_ep) > _DESYNC_GRACE_SEC):
                        expired_ids.append(int(ar["id"]))
                if expired_ids:
                    placeholders = ",".join("?" for _ in expired_ids)
                    conn.execute(
                        f"UPDATE armed_orders SET status = 'EXPIRED' WHERE id IN ({placeholders})",
                        expired_ids,
                    )
                    notes.append(f"btc_armed_expired={len(expired_ids)}")

                cur_q = conn.execute(
                    """
                    UPDATE mt5_queue
                    SET status = 'CANCELLED', updated_at = ?
                    WHERE UPPER(COALESCE(status,'')) IN ('QUEUED', 'PENDING')
                      AND (ticket IS NULL OR ticket = '' OR ticket = '0')
                      AND created_at IS NOT NULL
                      AND (? - created_at) > ?
                    """,
                    (now, now, _STALE_QUEUE_SEC),
                )
                if cur_q.rowcount:
                    notes.append(f"btc_queue_purged={cur_q.rowcount}")
                conn.commit()
            finally:
                conn.close()

        def _sync_deriv() -> None:
            deriv_db = BOT_CONFIGS["deriv"].db_path
            if not deriv_db.exists():
                return
            conn = _open_bot_rw(deriv_db)
            try:
                now_int = int(now)
                cur_pend = conn.execute(
                    """
                    UPDATE pending_setups
                    SET status = 'EXPIRED', closed_at = ?
                    WHERE UPPER(COALESCE(status,'')) = 'PENDING'
                      AND created_at IS NOT NULL
                      AND (? - created_at) > 5400
                    """,
                    (now_int, now_int),
                )
                if cur_pend.rowcount:
                    notes.append(f"deriv_pending_expired={cur_pend.rowcount}")

                mt5_row = conn.execute(
                    "SELECT value FROM bot_settings WHERE key = 'mt5_telemetry_json'"
                ).fetchone()
                tel_ts_row = conn.execute(
                    "SELECT value FROM bot_settings WHERE key = 'mt5_telemetry_updated_at'"
                ).fetchone()
                mt5_tel: dict[str, Any] = {}
                if mt5_row and mt5_row["value"]:
                    try:
                        mt5_tel = json.loads(mt5_row["value"])
                    except json.JSONDecodeError:
                        mt5_tel = {}
                mt5_ts = float(tel_ts_row["value"]) if tel_ts_row and tel_ts_row["value"] else 0.0
                if not grace_active and mt5_ts > 0.0 and (now - mt5_ts) <= MT5_TELEMETRY_STALE_SEC and "open_positions" in mt5_tel:
                    if int(mt5_tel.get("open_positions") or 0) == 0:
                        cur_trig = conn.execute(
                            """
                            UPDATE pending_setups
                            SET status = 'CLOSED', closed_at = ?
                            WHERE UPPER(COALESCE(status,'')) = 'TRIGGERED'
                              AND (created_at IS NULL OR (? - created_at) > ?)
                            """,
                            (now_int, now_int, int(_DESYNC_GRACE_SEC)),
                        )
                        if cur_trig.rowcount:
                            notes.append(f"deriv_triggered_closed={cur_trig.rowcount}")
                conn.commit()
            finally:
                conn.close()

        def _sync_gold() -> None:
            gold_db = BOT_CONFIGS["oro"].db_path
            if not gold_db.exists():
                return
            conn = _open_bot_rw(gold_db)
            try:
                rows = conn.execute(
                    "SELECT id, created_at, placed_at FROM trades WHERE UPPER(COALESCE(status,'')) IN ('SIGNAL_SENT', 'PENDING', 'PLACED', 'QUEUED', 'ARMED', 'PENDING_PLACED')"
                ).fetchall()
                to_expire: list[int] = []
                for r in rows:
                    p_ep = _parse_iso_epoch(r["placed_at"] or r["created_at"])
                    if p_ep and (now - p_ep) > 4500.0:
                        to_expire.append(int(r["id"]))
                if to_expire:
                    now_iso = dt.datetime.now(tz=dt.timezone.utc).isoformat()
                    placeholders = ",".join("?" for _ in to_expire)
                    conn.execute(
                        f"UPDATE trades SET status = 'EXPIRED', closed_at = ?, updated_at = ?, cancel_reason = 'Auto-reconciliada por expiración (>75m)' WHERE id IN ({placeholders})",
                        [now_iso, now_iso, *to_expire],
                    )
                    notes.append(f"gold_pending_expired={len(to_expire)}")
                    conn.commit()
            finally:
                conn.close()

        try:
            if norm == "btc":
                await asyncio.to_thread(_sync_btc)
            elif norm == "deriv":
                await asyncio.to_thread(_sync_deriv)
            elif norm == "gold":
                await asyncio.to_thread(_sync_gold)
        except Exception as exc:
            logger.warning("Auto-reconcile error on %s: %s", norm, exc)
            return False

        if notes:
            logger.info("Auto-reconciled %s before escalating ORDER_DESYNC: %s", norm, ", ".join(notes))
            self.store.enqueue_command(
                target_engine=norm,
                command="RECONCILE",
                payload={"auto_desync_sync": notes},
                issued_by="orchestrator:auto_reconcile",
                status="EXECUTED",
                result_msg=", ".join(notes),
            )
            return True
        return False

    async def _run_reconcile_cleanup(
        self,
        issued_by: str,
        target_engine: str | None = None,
    ) -> list[str]:
        """Purge stale/orphan queued orders across bots and enqueue RECONCILE commands."""
        notes: list[str] = []
        now = time.time()
        engines = (
            [normalize_engine_name(target_engine)]
            if target_engine and target_engine != "all"
            else ["btc", "gold", "deriv"]
        )

        for eng in engines:
            await self._auto_reconcile_desync(eng, {}, now)

        def _cleanup_btc_and_deriv() -> None:
            if "btc" in engines:
                btc_db = BOT_CONFIGS["btc"].db_path
                if btc_db.exists():
                    conn = _open_bot_rw(btc_db)
                    try:
                        cur = conn.execute(
                            """
                            UPDATE mt5_queue
                            SET status = 'CANCELLED', updated_at = ?
                            WHERE UPPER(COALESCE(status,'')) IN ('QUEUED', 'PENDING')
                              AND (ticket IS NULL OR ticket = '' OR ticket = '0')
                              AND created_at IS NOT NULL
                              AND (? - created_at) > ?
                            """,
                            (now, now, _STALE_QUEUE_SEC),
                        )
                        if cur.rowcount:
                            notes.append(f"btc_purged={cur.rowcount}")
                        conn.commit()
                    finally:
                        conn.close()

            if "deriv" in engines:
                deriv_db = BOT_CONFIGS["deriv"].db_path
                if deriv_db.exists():
                    conn = _open_bot_rw(deriv_db)
                    try:
                        cur = conn.execute(
                            """
                            UPDATE mt5_queue
                            SET status = 'CANCELLED'
                            WHERE UPPER(COALESCE(status,'')) IN ('QUEUED', 'PENDING')
                              AND (ticket IS NULL OR ticket = '' OR ticket = '0')
                              AND created_at IS NOT NULL
                              AND (? - created_at) > ?
                            """,
                            (int(now), int(_STALE_QUEUE_SEC)),
                        )
                        if cur.rowcount:
                            notes.append(f"deriv_purged={cur.rowcount}")
                        conn.commit()
                    finally:
                        conn.close()

        try:
            await asyncio.to_thread(_cleanup_btc_and_deriv)
        except Exception as exc:
            notes.append(f"cleanup_err:{exc}")

        for eng in engines:
            self.store.enqueue_command(
                target_engine=eng,
                command="RECONCILE",
                payload={"purged": notes},
                issued_by=issued_by,
                status="EXECUTED",
                result_msg=", ".join(notes) or "Reconciliado sin huérfanos",
            )
        return notes

    async def _run_systemctl(self, verb: str, service_name: str) -> tuple[bool, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                "sudo", "-n", "systemctl", verb, service_name,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15.0)
            if proc.returncode == 0:
                return True, stdout.decode("utf-8", errors="replace").strip() or "OK"
            err = stderr.decode("utf-8", errors="replace").strip() or stdout.decode("utf-8", errors="replace").strip()
            return False, err or f"exit={proc.returncode}"
        except Exception as exc:
            return False, str(exc)

    # ------------------------------------------------------------------
    # Unified Command Execution (FastAPI + Telegram)
    # ------------------------------------------------------------------

    async def execute_command(
        self,
        action: str,
        target_engine: str | None = None,
        issued_by: str = "api",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cmd = action.strip().upper()
        cp = self.store.get_control_plane()
        global_state = str(cp.get("global_state") or "RUNNING").upper()

        if cmd == "PAUSE_ALL":
            self._mt5_fail_cycles = 0
            self._mt5_stable_cycles = 0
            self._mt5_stable_since_mono = None
            self.store.set_manual_paused(None, True)
            self.store.update_control_plane(
                global_state="PAUSED",
                btc_enabled=0,
                gold_enabled=0,
                deriv_enabled=0,
                state_reason=f"Pausado manualmente por {issued_by}",
            )
            # Suppress offline/stale alerts during manual shutdown
            self.store.resolve_anomalies_by_filter(
                codes={"MT5_BRIDGE_OFFLINE", "MT5_LATENCY_HIGH", "FEED_STALE", "MT5_OFFLINE"}
            )
            notes: list[str] = []
            for eng in ("btc", "gold", "deriv"):
                self.store.enqueue_command(
                    target_engine=eng,
                    command="PAUSE",
                    issued_by=issued_by,
                    status="EXECUTED",
                    result_msg=f"PAUSE_ALL por {issued_by}",
                )
                notes.extend(
                    await self._apply_out_of_band_pause(eng, cancel_pending=False, close_all=False, stop_gold=False)
                )
            return {"ok": True, "action": cmd, "message": f"3 motores pausados ({', '.join(notes)})"}

        if cmd == "RESUME_ALL":
            # One-step clean unlock: reconcile + clear transient anomalies + resume all engines
            self._mt5_fail_cycles = 0
            self._mt5_stable_cycles = 0
            self._mt5_stable_since_mono = None
            self.store.set_manual_paused(None, False)
            rec_notes = await self._run_reconcile_cleanup(issued_by=issued_by)
            transient_codes = {
                "ORDER_DESYNC",
                "BROKER_REJECT_LOOP",
                "CIRCUIT_BREAKER",
                "MT5_BRIDGE_OFFLINE",
                "MT5_LATENCY_HIGH",
                "FEED_STALE",
                "MT5_OFFLINE",
            }
            cleared = self.store.resolve_anomalies_by_filter(codes=transient_codes)
            cleared.extend(self.store.resolve_anomalies_by_filter(include_sources={"bot_event"}))

            self.store.update_control_plane(
                global_state="RUNNING",
                btc_enabled=1,
                gold_enabled=1,
                deriv_enabled=1,
                state_reason=f"Reanudado por {issued_by}",
            )
            notes = []
            for eng in ("btc", "gold", "deriv"):
                notes.extend(await self._apply_out_of_band_resume(eng, start_gold_if_stopped=True))
                self.store.enqueue_command(
                    target_engine=eng,
                    command="RESUME",
                    issued_by=issued_by,
                    status="EXECUTED",
                    result_msg=f"RESUME_ALL por {issued_by}",
                )
            extra = f" | reconciliado({len(cleared)} anomalias limpiadas)" if (cleared or rec_notes) else ""
            return {"ok": True, "action": cmd, "message": f"3 motores reanudados ({', '.join(notes)}){extra}"}

        if cmd == "PAUSE_ENGINE":
            if not target_engine:
                return {"ok": False, "action": cmd, "message": "Falta target_engine (btc|gold|deriv)"}
            eng = normalize_engine_name(target_engine)
            self.store.set_manual_paused(eng, True)
            updated_cp = self.store.set_engine_enabled(eng, False, state_reason=f"{eng.upper()} pausado por {issued_by}")
            self.store.resolve_anomalies_by_filter(
                engine=eng,
                codes={"FEED_STALE", "MT5_OFFLINE"},
            )
            if (
                not bool(updated_cp.get("btc_enabled"))
                and not bool(updated_cp.get("gold_enabled"))
                and not bool(updated_cp.get("deriv_enabled"))
            ):
                self.store.update_control_plane(
                    global_state="PAUSED",
                    state_reason=f"Todos los motores pausados ({eng.upper()} por {issued_by})",
                )
                self.store.resolve_anomalies_by_filter(
                    codes={"MT5_BRIDGE_OFFLINE", "MT5_LATENCY_HIGH", "FEED_STALE"}
                )
            self.store.enqueue_command(
                target_engine=eng,
                command="PAUSE",
                issued_by=issued_by,
                status="EXECUTED",
                result_msg=f"Pausa granular por {issued_by}",
            )
            notes = await self._apply_out_of_band_pause(eng, cancel_pending=False, close_all=False, stop_gold=False)
            return {"ok": True, "action": cmd, "message": f"{eng.upper()} pausado ({', '.join(notes)})"}

        if cmd == "RESUME_ENGINE":
            if not target_engine:
                return {"ok": False, "action": cmd, "message": "Falta target_engine (btc|gold|deriv)"}
            eng = normalize_engine_name(target_engine)
            self.store.set_manual_paused(eng, False)
            rec_notes = await self._run_reconcile_cleanup(issued_by=issued_by, target_engine=eng)
            transient_codes = {
                "ORDER_DESYNC",
                "BROKER_REJECT_LOOP",
                "FEED_STALE",
                "MT5_OFFLINE",
            }
            cleared = self.store.resolve_anomalies_by_filter(engine=eng, codes=transient_codes)
            cleared.extend(self.store.resolve_anomalies_by_filter(engine=eng, include_sources={"bot_event"}))
            if global_state in {"KILL_SWITCH", "MT5_OFFLINE"}:
                cleared.extend(
                    self.store.resolve_anomalies_by_filter(
                        codes={"CIRCUIT_BREAKER", "MT5_BRIDGE_OFFLINE", "MT5_LATENCY_HIGH"}
                    )
                )
            if global_state in {"PAUSED", "SAFE_MODE", "KILL_SWITCH", "MT5_OFFLINE"}:
                self.store.update_control_plane(
                    global_state="RUNNING",
                    state_reason=f"Reanudado {eng.upper()} por {issued_by}",
                )
            self.store.set_engine_enabled(eng, True, state_reason=f"{eng.upper()} habilitado por {issued_by}")
            notes = await self._apply_out_of_band_resume(eng, start_gold_if_stopped=True)
            self.store.enqueue_command(
                target_engine=eng,
                command="RESUME",
                issued_by=issued_by,
                status="EXECUTED",
                result_msg=f"Reanudación granular por {issued_by}",
            )
            extra = f" | reconciliado({len(cleared)} anomalias)" if (cleared or rec_notes) else ""
            return {"ok": True, "action": cmd, "message": f"{eng.upper()} reanudado ({', '.join(notes)}){extra}"}

        if cmd == "RECONCILE":
            notes = await self._run_reconcile_cleanup(issued_by=issued_by)
            cleanup_codes = {
                "ORDER_DESYNC",
                "BROKER_REJECT_LOOP",
                "CIRCUIT_BREAKER",
                "FEED_STALE",
                "MT5_BRIDGE_OFFLINE",
                "MT5_LATENCY_HIGH",
                "MT5_OFFLINE",
            }
            resolved = self.store.resolve_anomalies_by_filter(codes=cleanup_codes)
            resolved.extend(self.store.resolve_anomalies_by_filter(include_sources={"bot_event"}))
            for res_anom in resolved:
                await self.telegram.notify_anomaly_event(res_anom, "RESOLVED")

            if global_state == "KILL_SWITCH":
                self.store.update_control_plane(
                    global_state="PAUSED",
                    state_reason=f"Reconciliado tras CIRCUIT_BREAKER por {issued_by} — listo para RESUME_ALL",
                )
            return {
                "ok": True,
                "action": cmd,
                "message": (
                    f"Reconciliación completada ({', '.join(notes) if notes else 'cola limpia'}; "
                    f"{len(resolved)} anomalía(s) resuelta(s))"
                ),
            }

        if cmd == "CIRCUIT_BREAKER":
            reason = str((payload or {}).get("reason") or f"Activación manual por {issued_by}")
            self.store.upsert_anomaly(
                fingerprint="CIRCUIT_BREAKER:manual",
                engine="all",
                severity="CRITICAL",
                code="CIRCUIT_BREAKER",
                title="CIRCUIT BREAKER activado manualmente",
                root_cause=reason,
                suggested_action="Ejecutar RECONCILE antes de reanudar los motores.",
            )
            await self._trigger_circuit_breaker(reason, issued_by=issued_by)
            return {"ok": True, "action": cmd, "message": f"CIRCUIT_BREAKER activado: {reason}"}

        if cmd == "RESOLVE_ANOMALY":
            ident = (payload or {}).get("fingerprint") or (payload or {}).get("anomaly_id") or target_engine
            if not ident:
                return {"ok": False, "action": cmd, "message": "Falta fingerprint o anomaly_id"}
            resolved = self.store.resolve_anomaly(ident)
            if not resolved:
                return {"ok": False, "action": cmd, "message": f"Anomalía '{ident}' no encontrada o ya resuelta"}
            await self.telegram.notify_anomaly_event(resolved, "RESOLVED")
            return {"ok": True, "action": cmd, "message": f"Anomalía resuelta: {resolved.get('code')}"}

        return {"ok": False, "action": cmd, "message": f"Comando no soportado: {cmd}"}
