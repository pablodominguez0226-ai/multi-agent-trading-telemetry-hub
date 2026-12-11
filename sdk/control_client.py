"""Lightweight, zero-dependency stdlib client for Trading Control Plane.

Safe to import from any bot virtualenv (.venv) without third-party packages.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

_LOGGER = logging.getLogger("sdk.control_client")

DEFAULT_CONTROL_PLANE_DB = "/home/pablo/apps/trading-hub-3d/data/control_plane.db"

_ENGINE_ALIASES: dict[str, str] = {
    "oro": "gold",
    "gold": "gold",
    "btc": "btc",
    "deriv": "deriv",
}

_ENGINE_ENABLED_COL: dict[str, str] = {
    "btc": "btc_enabled",
    "gold": "gold_enabled",
    "deriv": "deriv_enabled",
}

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=250;

CREATE TABLE IF NOT EXISTS trading_control_plane (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    global_state TEXT NOT NULL DEFAULT 'RUNNING',
    btc_enabled INTEGER DEFAULT 1,
    gold_enabled INTEGER DEFAULT 1,
    deriv_enabled INTEGER DEFAULT 1,
    max_daily_dd_usd REAL NOT NULL,
    max_engine_dd_usd REAL NOT NULL,
    mt5_latency_warn_ms REAL DEFAULT 1200.0,
    mt5_latency_crit_ms REAL DEFAULT 5000.0,
    manual_paused_json TEXT,
    state_reason TEXT,
    updated_at TEXT
);

CREATE TABLE IF NOT EXISTS engine_heartbeats (
    engine TEXT PRIMARY KEY,
    pid INTEGER,
    last_heartbeat_ts REAL,
    loop_latency_ms REAL,
    floating_pnl_usd REAL DEFAULT 0.0,
    daily_realized_pnl_usd REAL DEFAULT 0.0,
    open_positions INTEGER DEFAULT 0,
    pending_orders INTEGER DEFAULT 0,
    status TEXT,
    meta_json TEXT
);

CREATE TABLE IF NOT EXISTS control_commands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_engine TEXT NOT NULL,
    command TEXT NOT NULL,
    payload_json TEXT,
    status TEXT DEFAULT 'PENDING',
    issued_by TEXT,
    created_at TEXT,
    ack_at TEXT,
    result_msg TEXT
);

CREATE INDEX IF NOT EXISTS idx_control_commands_pending
    ON control_commands (status, target_engine, id);

CREATE TABLE IF NOT EXISTS anomalies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT UNIQUE,
    engine TEXT,
    severity TEXT,
    code TEXT,
    title TEXT,
    root_cause TEXT,
    suggested_action TEXT,
    active INTEGER DEFAULT 1,
    occurrences INTEGER DEFAULT 1,
    first_seen_at TEXT,
    last_seen_at TEXT,
    source TEXT DEFAULT 'orchestrator',
    pending_notify INTEGER DEFAULT 0
);
"""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return dt.datetime.now(tz=dt.timezone.utc).isoformat()


def normalize_engine_name(engine_name: str) -> str:
    """Normalize bot/engine name (accepting 'oro' alias for 'gold')."""
    key = (engine_name or "").strip().lower()
    if key not in _ENGINE_ALIASES:
        raise ValueError(f"Unsupported engine_name={engine_name!r}; expected one of btc, gold, deriv")
    return _ENGINE_ALIASES[key]


def init_control_plane_db(
    db_path: str | Path = DEFAULT_CONTROL_PLANE_DB,
    max_daily_dd_usd: float = 150.0,
    max_engine_dd_usd: float = 75.0,
) -> Path:
    """Create and initialize control_plane.db in WAL mode with the 4 required tables."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=2.0)
    try:
        conn.executescript(SCHEMA_SQL)
        for alter_sql in (
            "ALTER TABLE trading_control_plane ADD COLUMN manual_paused_json TEXT",
            "ALTER TABLE anomalies ADD COLUMN source TEXT DEFAULT 'orchestrator'",
            "ALTER TABLE anomalies ADD COLUMN pending_notify INTEGER DEFAULT 0",
        ):
            try:
                conn.execute(alter_sql)
            except sqlite3.OperationalError:
                pass
        now_iso = utc_now_iso()
        conn.execute(
            """
            INSERT OR IGNORE INTO trading_control_plane (
                id, global_state, btc_enabled, gold_enabled, deriv_enabled,
                max_daily_dd_usd, max_engine_dd_usd,
                mt5_latency_warn_ms, mt5_latency_crit_ms,
                state_reason, updated_at
            ) VALUES (1, 'RUNNING', 1, 1, 1, ?, ?, 1200.0, 5000.0, 'Initialized', ?)
            """,
            (float(max_daily_dd_usd), float(max_engine_dd_usd), now_iso),
        )
        conn.commit()
    finally:
        conn.close()
    return path


class ControlPlaneClient:
    """Non-blocking cached SQLite client for trading engine loops."""

    def __init__(
        self,
        engine_name: str,
        db_path: str = DEFAULT_CONTROL_PLANE_DB,
        cache_ttl: float = 0.5,
        fail_safe_grace_sec: float = 3.0,
        read_timeout_sec: float = 0.15,
    ) -> None:
        self.engine_name = normalize_engine_name(engine_name)
        self._enabled_col = _ENGINE_ENABLED_COL[self.engine_name]
        self.db_path = Path(db_path)
        self.cache_ttl = max(0.0, float(cache_ttl))
        self.fail_safe_grace_sec = max(self.cache_ttl, float(fail_safe_grace_sec))
        self.read_timeout_sec = max(0.05, float(read_timeout_sec))

        self._lock = threading.Lock()
        self._last_check_mono: float = 0.0
        self._last_valid_mono: float = 0.0
        self._cached_decision: tuple[bool, str] | None = None

    def _open_ro(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            raise sqlite3.OperationalError(f"Control plane DB missing: {self.db_path}")
        resolved = self.db_path.resolve()
        conn = sqlite3.connect(
            f"file:{resolved}?mode=ro",
            uri=True,
            timeout=self.read_timeout_sec,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        conn.execute(f"PRAGMA busy_timeout = {int(self.read_timeout_sec * 1000)};")
        return conn

    def _open_rw(self) -> sqlite3.Connection:
        if not self.db_path.exists():
            init_control_plane_db(self.db_path)
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=0.5,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=250;")
        return conn

    def can_trade(self) -> tuple[bool, str]:
        """Return (allowed, reason) using 0.5s cache and 3.0s busy-grace before fail-safe."""
        now_mono = time.monotonic()
        with self._lock:
            if (
                self._cached_decision is not None
                and (now_mono - self._last_check_mono) < self.cache_ttl
            ):
                return self._cached_decision

            try:
                conn = self._open_ro()
                try:
                    row = conn.execute(
                        f"""
                        SELECT global_state, {self._enabled_col} AS engine_enabled, state_reason
                        FROM trading_control_plane
                        WHERE id = 1
                        """
                    ).fetchone()
                finally:
                    conn.close()

                if row is None:
                    decision = (False, "FAIL_SAFE: trading_control_plane row id=1 missing")
                else:
                    global_state = str(row["global_state"] or "UNKNOWN").upper()
                    enabled = int(row["engine_enabled"] or 0) == 1
                    reason_txt = str(row["state_reason"] or "").strip()

                    if global_state != "RUNNING":
                        detail = f"{global_state}: {reason_txt}" if reason_txt else global_state
                        decision = (False, detail)
                    elif not enabled:
                        detail = (
                            f"{self.engine_name.upper()}_DISABLED: {reason_txt}"
                            if reason_txt
                            else f"{self.engine_name.upper()}_DISABLED"
                        )
                        decision = (False, detail)
                    else:
                        decision = (True, "RUNNING")

                self._cached_decision = decision
                self._last_check_mono = now_mono
                self._last_valid_mono = now_mono
                return decision

            except (sqlite3.Error, OSError) as exc:
                if (
                    self._cached_decision is not None
                    and (now_mono - self._last_valid_mono) <= self.fail_safe_grace_sec
                ):
                    self._last_check_mono = now_mono
                    allowed, cached_reason = self._cached_decision
                    return (allowed, f"{cached_reason} (cached_grace)")

                fail_decision = (False, f"FAIL_SAFE: control_plane unreachable ({exc})")
                self._cached_decision = fail_decision
                self._last_check_mono = now_mono
                return fail_decision

    def heartbeat(
        self,
        *,
        pid: int | None = None,
        loop_latency_ms: float | None = None,
        floating_pnl_usd: float = 0.0,
        daily_realized_pnl_usd: float = 0.0,
        open_positions: int = 0,
        pending_orders: int = 0,
        status: str = "RUNNING",
        meta: dict[str, Any] | None = None,
        command_handler: Callable[[dict[str, Any]], tuple[bool, str]] | None = None,
    ) -> list[dict[str, Any]]:
        """Write engine heartbeat metrics and ACK/EXECUTE pending control_commands."""
        now_ts = time.time()
        effective_pid = pid if pid is not None else os.getpid()

        processed: list[dict[str, Any]] = []
        conn = self._open_rw()
        try:
            merged_meta: dict[str, Any] = {}
            existing_hb = conn.execute(
                "SELECT meta_json FROM engine_heartbeats WHERE engine = ?",
                (self.engine_name,),
            ).fetchone()
            if existing_hb and existing_hb["meta_json"]:
                try:
                    parsed_existing = json.loads(existing_hb["meta_json"])
                    if isinstance(parsed_existing, dict):
                        merged_meta.update(parsed_existing)
                except json.JSONDecodeError:
                    pass
            if meta:
                for k, v in meta.items():
                    if k == "mt5_ts" and v is None:
                        continue
                    merged_meta[k] = v
            meta_json = (
                json.dumps(merged_meta, separators=(",", ":"), ensure_ascii=False)
                if merged_meta
                else None
            )
            conn.execute(
                """
                INSERT INTO engine_heartbeats (
                    engine, pid, last_heartbeat_ts, loop_latency_ms,
                    floating_pnl_usd, daily_realized_pnl_usd,
                    open_positions, pending_orders, status, meta_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(engine) DO UPDATE SET
                    pid = excluded.pid,
                    last_heartbeat_ts = excluded.last_heartbeat_ts,
                    loop_latency_ms = excluded.loop_latency_ms,
                    floating_pnl_usd = excluded.floating_pnl_usd,
                    daily_realized_pnl_usd = excluded.daily_realized_pnl_usd,
                    open_positions = excluded.open_positions,
                    pending_orders = excluded.pending_orders,
                    status = excluded.status,
                    meta_json = excluded.meta_json
                """,
                (
                    self.engine_name,
                    int(effective_pid),
                    float(now_ts),
                    float(loop_latency_ms) if loop_latency_ms is not None else None,
                    float(floating_pnl_usd),
                    float(daily_realized_pnl_usd),
                    int(open_positions),
                    int(pending_orders),
                    str(status),
                    meta_json,
                ),
            )

            rows = conn.execute(
                """
                SELECT id, target_engine, command, payload_json, issued_by, created_at
                FROM control_commands
                WHERE status = 'PENDING' AND target_engine IN (?, 'all')
                ORDER BY id ASC
                """,
                (self.engine_name,),
            ).fetchall()

            for row in rows:
                cmd_id = int(row["id"])
                ack_iso = utc_now_iso()
                conn.execute(
                    "UPDATE control_commands SET status = 'ACK', ack_at = ? WHERE id = ? AND status = 'PENDING'",
                    (ack_iso, cmd_id),
                )
                payload: dict[str, Any] = {}
                if row["payload_json"]:
                    try:
                        payload = json.loads(row["payload_json"])
                    except json.JSONDecodeError:
                        payload = {}
                cmd_dict: dict[str, Any] = {
                    "id": cmd_id,
                    "target_engine": row["target_engine"],
                    "command": row["command"],
                    "payload": payload,
                    "issued_by": row["issued_by"],
                    "created_at": row["created_at"],
                    "ack_at": ack_iso,
                }

                if command_handler is not None:
                    try:
                        ok, msg = command_handler(cmd_dict)
                        final_status = "EXECUTED" if ok else "FAILED"
                    except Exception as exc:
                        final_status = "FAILED"
                        msg = f"Handler error: {exc}"
                else:
                    final_status = "EXECUTED"
                    msg = f"ACK & consumed by {self.engine_name}"

                conn.execute(
                    "UPDATE control_commands SET status = ?, result_msg = ? WHERE id = ?",
                    (final_status, str(msg)[:500], cmd_id),
                )
                cmd_dict["status"] = final_status
                cmd_dict["result_msg"] = msg
                processed.append(cmd_dict)

            conn.commit()
        finally:
            conn.close()

        return processed


def report_orchestrator_event(
    *,
    engine: str,
    code: str,
    severity: str = "WARN",
    title: str = "",
    root_cause: str = "",
    suggested_action: str = "",
    fingerprint: str | None = None,
    orchestrator_url: str | None = None,
    timeout_sec: float = 1.5,
) -> bool:
    """Best-effort HTTP POST of a technical error/anomaly event to the Orchestrator (:8091)."""
    base = (orchestrator_url or os.getenv("ORCHESTRATOR_API_URL", "http://127.0.0.1:8091")).rstrip("/")
    url = f"{base}/api/orchestrator/events"
    norm_eng = engine.strip().lower()
    if norm_eng in _ENGINE_ALIASES:
        norm_eng = _ENGINE_ALIASES[norm_eng]
    payload = {
        "engine": norm_eng,
        "code": str(code or "BOT_ERROR").strip().upper(),
        "severity": str(severity or "WARN").strip().upper(),
        "title": str(title or code)[:200],
        "root_cause": str(root_cause or title or code)[:600],
        "suggested_action": str(suggested_action or "Revisar logs del servicio afectado.")[:400],
    }
    if fingerprint:
        payload["fingerprint"] = str(fingerprint)
    headers = {"Content-Type": "application/json"}
    api_token = os.getenv("HUB_API_TOKEN", "").strip()
    if api_token:
        headers["X-API-Token"] = api_token
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(0.2, float(timeout_sec))) as resp:
            return 200 <= getattr(resp, "status", 200) < 300
    except Exception as exc:
        _LOGGER.debug("No se pudo reportar evento al Orquestador (%s): %s", code, exc)
        return False
