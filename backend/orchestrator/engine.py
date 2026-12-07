"""Async Trading Control Plane Orchestrator Engine (cooperative + out-of-band)."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

from backend.adapters.base import collect_systemd_health, open_sqlite_ro
from backend.orchestrator.config import (
    BOT_CONFIGS,
    EMERGENCY_CLOSE_POSITIONS,
    FEED_STALE_SEC,
    MT5_RECONNECT_CYCLES,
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
        self._last_cycle_ts: float = 0.0
        self._running = False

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

        # 2. Update engine_heartbeats in control_plane.db
        for eng in ("gold", "btc", "deriv"):
            h = healths[eng]
            p = probes[eng]
            svc_active = h.active_state == "active"
            status_label = "RUNNING" if svc_active else h.active_state.upper()
            if p.get("paused") and svc_active:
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
                    "paused_flag": bool(p.get("paused")),
                    "mt5_ts": p.get("mt5_ts"),
                    "mt5_latency_ms": p.get("mt5_latency_ms"),
                    "db_error": p.get("db_error"),
                },
            )

        # 3. Collect detected anomalies for this cycle
        detected: list[dict[str, str]] = []
        self._detect_systemd_anomalies(healths, cp, detected)
        self._detect_db_anomalies(probes, detected)
        self._detect_desync_anomalies(probes, now, detected)
        self._detect_reject_loop_anomalies(probes, detected)
        self._detect_feed_stale_anomalies(healths, probes, now, detected)

        # 4. Supervise MT5 Bridge / Windows 11 / Tailscale + Auto-Pause / Auto-Heal
        await self._supervise_mt5_bridge(cp, healths, probes, win_ok, win_reason, now, detected)

        # 5. Evaluate Drawdown Guard (Aggregated + Per-Engine)
        cp = self.store.get_control_plane()
        await self._evaluate_drawdown_guard(cp, detected)

        # 6. Persist anomalies & emit anti-spam Telegram notifications
        active_fps: set[str] = set()
        for item in detected:
            active_fps.add(item["fingerprint"])
            anom, event_type = self.store.upsert_anomaly(**item)
            if event_type in {"NEW", "ESCALATED"}:
                await self.telegram.notify_anomaly_event(anom, event_type)

        resolved_list = self.store.resolve_absent_anomalies(
            active_fps,
            preserve_codes={"CIRCUIT_BREAKER"},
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
                    "SELECT id, created_at, status FROM armed_orders WHERE UPPER(COALESCE(status, '')) NOT IN ('CANCELLED', 'EXPIRED', 'FILLED')"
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

        # Desync check: Python active_position vs MT5 has_position (with 20s grace for open/close transitions)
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
                    "SELECT id, symbol, status, ticket, created_at FROM pending_setups WHERE UPPER(COALESCE(status,'')) IN ('PENDING', 'TRIGGERED')"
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

        triggered_rows = [r for r in setups if (r["status"] or "").upper() == "TRIGGERED"]
        pending_rows = [r for r in setups if (r["status"] or "").upper() == "PENDING"]
        mt5_open_pos = int(mt5_tel.get("open_positions") or 0)
        out["open_positions"] = max(mt5_open_pos, len(triggered_rows))
        out["pending_orders"] = len(pending_rows)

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
            if st.startswith("ERROR") and c_at and (now - c_at) <= _RECENT_ERROR_WINDOW_SEC:
                recent_rejects += 1

        out["mt5_latency_ms"] = max_stale_ms
        out["stale_queue_count"] = stale_q
        out["recent_rejects"] = recent_rejects

        if mt5_ts and (now - mt5_ts) <= MT5_TELEMETRY_STALE_SEC and "open_positions" in mt5_tel:
            old_triggered = [
                r for r in triggered_rows if not r["created_at"] or (now - float(r["created_at"])) > _DESYNC_GRACE_SEC
            ]
            if old_triggered and mt5_open_pos == 0:
                out["desync_reason"] = f"{len(old_triggered)} setup(s) TRIGGERED en pending_setups pero MT5 open_positions=0"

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
                trades = conn.execute(
                    "SELECT id, status, pnl_usd, closed_at, created_at, placed_at FROM trades"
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
        latencies: list[float] = []
        for t in trades:
            st = (t["status"] or "").upper()
            if st in open_statuses:
                open_cnt += 1
            elif st in pend_statuses:
                pend_cnt += 1
            if (st in closed_statuses or t["closed_at"]) and (t["closed_at"] or "").startswith(today_prefix):
                daily_realized += float(t["pnl_usd"] or 0.0)
            c_ep = _parse_iso_epoch(t["created_at"])
            p_ep = _parse_iso_epoch(t["placed_at"])
            if c_ep and p_ep and p_ep >= c_ep:
                latencies.append(round((p_ep - c_ep) * 1000.0, 1))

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

        log_path = BOT_CONFIGS["oro"].log_path
        if log_path and log_path.is_file():
            mtime = log_path.stat().st_mtime
            out["heartbeat_ts"] = mtime
            out["feed_age_sec"] = round(max(0.0, now - mtime), 1)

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

        if port is not None:
            try:
                _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=1.5)
                writer.close()
                await writer.wait_closed()
                return True, None
            except Exception as exc:
                return False, f"TCP {host}:{port} unreachable ({exc})"

        try:
            proc = await asyncio.create_subprocess_exec(
                "ping", "-c", "1", "-W", "1", host,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.communicate(), timeout=2.0)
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
        _now: float,
        out: list[dict[str, str]],
    ) -> None:
        gold_open = _is_gold_market_open()
        for eng, p in probes.items():
            if healths[eng].active_state != "active":
                continue
            if eng == "gold" and not gold_open:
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
    ) -> None:
        global_state = str(cp.get("global_state") or "RUNNING").upper()
        warn_ms = float(cp.get("mt5_latency_warn_ms") or 1200.0)
        crit_ms = float(cp.get("mt5_latency_crit_ms") or 5000.0)

        mt5_engines_active = [
            eng for eng in ("btc", "deriv")
            if healths[eng].active_state == "active"
        ]

        stale_reasons: list[str] = []
        high_lat_ms: float | None = None

        if not win_ok and win_reason:
            stale_reasons.append(win_reason)

        for eng in mt5_engines_active:
            p = probes[eng]
            if eng == "deriv" and not p.get("mt5_auto", True):
                continue
            mt5_ts = p.get("mt5_ts")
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

        bridge_degraded = bool(stale_reasons) and (bool(mt5_engines_active) or not win_ok)
        if bridge_degraded:
            self._mt5_stable_cycles = 0
            reason_txt = "; ".join(stale_reasons)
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

        # Reconnect / Auto-Heal when MT5_OFFLINE recovers cleanly for 3 consecutive cycles (6s)
        if global_state == "MT5_OFFLINE":
            self._mt5_stable_cycles += 1
            if self._mt5_stable_cycles >= MT5_RECONNECT_CYCLES:
                self._mt5_stable_cycles = 0
                await self._run_reconcile_cleanup(issued_by="orchestrator:auto_heal")
                self.store.update_control_plane(
                    global_state="RUNNING",
                    btc_enabled=1,
                    gold_enabled=1,
                    deriv_enabled=1,
                    state_reason="Auto-Heal: MT5 estable 3 ciclos consecutivos tras reconciliación",
                )
                for eng in ("btc", "gold", "deriv"):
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
                    "[AUTO-HEAL] Puente MT5 estable durante 6s. Órdenes huérfanas purgadas y estado restaurado a RUNNING."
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

    async def _run_reconcile_cleanup(self, issued_by: str) -> list[str]:
        """Purge stale/orphan queued orders across bots and enqueue RECONCILE commands."""
        notes: list[str] = []
        now = time.time()

        def _cleanup_btc_and_deriv() -> None:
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

        for eng in ("btc", "gold", "deriv"):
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
            self.store.update_control_plane(
                global_state="PAUSED",
                btc_enabled=0,
                gold_enabled=0,
                deriv_enabled=0,
                state_reason=f"Pausado manualmente por {issued_by}",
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
            if global_state == "KILL_SWITCH":
                return {
                    "ok": False,
                    "action": cmd,
                    "message": "KILL_SWITCH / CIRCUIT_BREAKER activo. Ejecuta RECONCILE primero para desbloquear.",
                }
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
            return {"ok": True, "action": cmd, "message": f"3 motores reanudados ({', '.join(notes)})"}

        if cmd == "PAUSE_ENGINE":
            if not target_engine:
                return {"ok": False, "action": cmd, "message": "Falta target_engine (btc|gold|deriv)"}
            eng = normalize_engine_name(target_engine)
            self.store.set_engine_enabled(eng, False, state_reason=f"{eng.upper()} pausado por {issued_by}")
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
            if global_state == "KILL_SWITCH":
                return {
                    "ok": False,
                    "action": cmd,
                    "message": "KILL_SWITCH / CIRCUIT_BREAKER activo. Ejecuta RECONCILE primero.",
                }
            if not target_engine:
                return {"ok": False, "action": cmd, "message": "Falta target_engine (btc|gold|deriv)"}
            eng = normalize_engine_name(target_engine)
            if global_state in {"PAUSED", "SAFE_MODE"}:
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
            return {"ok": True, "action": cmd, "message": f"{eng.upper()} reanudado ({', '.join(notes)})"}

        if cmd == "RECONCILE":
            notes = await self._run_reconcile_cleanup(issued_by=issued_by)
            # Resolve CIRCUIT_BREAKER anomaly & clear KILL_SWITCH lock -> PAUSED so operator can RESUME
            cb_anom = self.store.resolve_anomaly("CIRCUIT_BREAKER:drawdown")
            if cb_anom:
                await self.telegram.notify_anomaly_event(cb_anom, "RESOLVED")
            manual_cb = self.store.resolve_anomaly("CIRCUIT_BREAKER:manual")
            if manual_cb:
                await self.telegram.notify_anomaly_event(manual_cb, "RESOLVED")

            if global_state == "KILL_SWITCH":
                self.store.update_control_plane(
                    global_state="PAUSED",
                    state_reason=f"Reconciliado tras CIRCUIT_BREAKER por {issued_by} — listo para RESUME_ALL",
                )
            return {
                "ok": True,
                "action": cmd,
                "message": f"Reconciliación completada ({', '.join(notes) if notes else 'cola limpia'})",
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
