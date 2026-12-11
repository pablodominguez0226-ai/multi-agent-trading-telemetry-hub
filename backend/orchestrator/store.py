"""Thread-safe SQLite WAL persistence layer for control_plane.db."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from backend.orchestrator.config import (
    CONTROL_PLANE_DB_PATH,
    MAX_DAILY_DD_USD,
    MAX_ENGINE_DD_USD,
)
from sdk.control_client import init_control_plane_db, normalize_engine_name, utc_now_iso

_SEVERITY_RANK = {"INFO": 1, "WARN": 2, "CRITICAL": 3}
_ENGINE_COLS = {"btc": "btc_enabled", "gold": "gold_enabled", "deriv": "deriv_enabled"}


class ControlPlaneStore:
    """Manages state, heartbeats, commands, and anomalies in data/control_plane.db."""

    def __init__(
        self,
        db_path: Path = CONTROL_PLANE_DB_PATH,
        max_daily_dd_usd: float = MAX_DAILY_DD_USD,
        max_engine_dd_usd: float = MAX_ENGINE_DD_USD,
    ) -> None:
        self.db_path = Path(db_path)
        self.max_daily_dd_usd = float(max_daily_dd_usd)
        self.max_engine_dd_usd = float(max_engine_dd_usd)
        self._lock = threading.Lock()
        self.initialize()

    def initialize(self) -> None:
        with self._lock:
            init_control_plane_db(
                self.db_path,
                max_daily_dd_usd=self.max_daily_dd_usd,
                max_engine_dd_usd=self.max_engine_dd_usd,
            )
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE trading_control_plane
                    SET max_daily_dd_usd = ?, max_engine_dd_usd = ?
                    WHERE id = 1
                    """,
                    (self.max_daily_dd_usd, self.max_engine_dd_usd),
                )
                conn.commit()
            finally:
                conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=2.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=250;")
        return conn

    def get_control_plane(self) -> dict[str, Any]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute("SELECT * FROM trading_control_plane WHERE id = 1").fetchone()
                return dict(row) if row else {}
            finally:
                conn.close()

    def update_control_plane(
        self,
        *,
        global_state: str | None = None,
        btc_enabled: int | bool | None = None,
        gold_enabled: int | bool | None = None,
        deriv_enabled: int | bool | None = None,
        state_reason: str | None = None,
    ) -> dict[str, Any]:
        updates: list[str] = ["updated_at = ?"]
        params: list[Any] = [utc_now_iso()]

        if global_state is not None:
            updates.append("global_state = ?")
            params.append(str(global_state).upper())
        if btc_enabled is not None:
            updates.append("btc_enabled = ?")
            params.append(1 if btc_enabled else 0)
        if gold_enabled is not None:
            updates.append("gold_enabled = ?")
            params.append(1 if gold_enabled else 0)
        if deriv_enabled is not None:
            updates.append("deriv_enabled = ?")
            params.append(1 if deriv_enabled else 0)
        if state_reason is not None:
            updates.append("state_reason = ?")
            params.append(state_reason[:500])

        params.append(1)
        sql = f"UPDATE trading_control_plane SET {', '.join(updates)} WHERE id = ?"
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(sql, params)
                conn.commit()
                row = conn.execute("SELECT * FROM trading_control_plane WHERE id = 1").fetchone()
                return dict(row) if row else {}
            finally:
                conn.close()

    def get_manual_paused(self) -> dict[str, bool]:
        cp = self.get_control_plane()
        raw = cp.get("manual_paused_json")
        out = {"btc": False, "gold": False, "deriv": False}
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    for eng in out:
                        if eng in parsed:
                            out[eng] = bool(parsed[eng])
            except json.JSONDecodeError:
                pass
        return out

    def set_manual_paused(self, engine: str | None, paused: bool) -> dict[str, bool]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT manual_paused_json FROM trading_control_plane WHERE id = 1"
                ).fetchone()
                state = {"btc": False, "gold": False, "deriv": False}
                if row and row["manual_paused_json"]:
                    try:
                        parsed = json.loads(row["manual_paused_json"])
                        if isinstance(parsed, dict):
                            for eng in state:
                                if eng in parsed:
                                    state[eng] = bool(parsed[eng])
                    except json.JSONDecodeError:
                        pass
                if engine is None:
                    for eng in state:
                        state[eng] = bool(paused)
                else:
                    norm = normalize_engine_name(engine)
                    state[norm] = bool(paused)
                conn.execute(
                    "UPDATE trading_control_plane SET manual_paused_json = ?, updated_at = ? WHERE id = 1",
                    (json.dumps(state, separators=(",", ":")), utc_now_iso()),
                )
                conn.commit()
                return state
            finally:
                conn.close()

    def set_engine_enabled(self, engine: str, enabled: bool, state_reason: str | None = None) -> dict[str, Any]:
        norm = normalize_engine_name(engine)
        col = _ENGINE_COLS[norm]
        updates = [f"{col} = ?", "updated_at = ?"]
        params: list[Any] = [1 if enabled else 0, utc_now_iso()]
        if state_reason is not None:
            updates.append("state_reason = ?")
            params.append(state_reason[:500])
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(f"UPDATE trading_control_plane SET {', '.join(updates)} WHERE id = 1", params)
                conn.commit()
                row = conn.execute("SELECT * FROM trading_control_plane WHERE id = 1").fetchone()
                return dict(row) if row else {}
            finally:
                conn.close()

    def upsert_heartbeat(
        self,
        *,
        engine: str,
        pid: int | None,
        last_heartbeat_ts: float | None,
        loop_latency_ms: float | None,
        floating_pnl_usd: float,
        daily_realized_pnl_usd: float,
        open_positions: int,
        pending_orders: int,
        status: str,
        meta: dict[str, Any] | None = None,
    ) -> None:
        norm = normalize_engine_name(engine)
        hb_ts = float(last_heartbeat_ts) if last_heartbeat_ts is not None else time.time()
        with self._lock:
            conn = self._connect()
            try:
                # Preserve bot SDK loop_latency_ms if orchestrator didn't measure one and SDK reported recently (<10s)
                existing = conn.execute(
                    "SELECT last_heartbeat_ts, loop_latency_ms, meta_json FROM engine_heartbeats WHERE engine = ?",
                    (norm,),
                ).fetchone()
                effective_latency = loop_latency_ms
                if (
                    effective_latency is None
                    and existing is not None
                    and existing["loop_latency_ms"] is not None
                    and existing["last_heartbeat_ts"] is not None
                    and (time.time() - float(existing["last_heartbeat_ts"])) < 10.0
                ):
                    effective_latency = float(existing["loop_latency_ms"])

                merged_meta: dict[str, Any] = {}
                if existing is not None and existing["meta_json"]:
                    try:
                        parsed_existing = json.loads(existing["meta_json"])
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
                        norm,
                        int(pid) if pid is not None else None,
                        hb_ts,
                        float(effective_latency) if effective_latency is not None else None,
                        round(float(floating_pnl_usd), 2),
                        round(float(daily_realized_pnl_usd), 2),
                        int(open_positions),
                        int(pending_orders),
                        str(status),
                        meta_json,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

    def get_heartbeats(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT * FROM engine_heartbeats ORDER BY engine ASC").fetchall()
                result: dict[str, dict[str, Any]] = {}
                for r in rows:
                    d = dict(r)
                    if d.get("meta_json"):
                        try:
                            d["meta"] = json.loads(d["meta_json"])
                        except json.JSONDecodeError:
                            d["meta"] = {}
                    else:
                        d["meta"] = {}
                    result[d["engine"]] = d
                return result
            finally:
                conn.close()

    def enqueue_command(
        self,
        *,
        target_engine: str,
        command: str,
        payload: dict[str, Any] | None = None,
        issued_by: str = "orchestrator",
        status: str = "PENDING",
        result_msg: str | None = None,
    ) -> dict[str, Any]:
        target = target_engine.strip().lower()
        if target != "all":
            target = normalize_engine_name(target)
        now_iso = utc_now_iso()
        ack_at = now_iso if status in {"ACK", "EXECUTED", "FAILED"} else None
        payload_json = json.dumps(payload, separators=(",", ":"), ensure_ascii=False) if payload else None
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO control_commands (
                        target_engine, command, payload_json, status, issued_by, created_at, ack_at, result_msg
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        target,
                        command.upper(),
                        payload_json,
                        status.upper(),
                        issued_by,
                        now_iso,
                        ack_at,
                        result_msg[:500] if result_msg else None,
                    ),
                )
                conn.commit()
                row = conn.execute(
                    "SELECT * FROM control_commands WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
                return dict(row) if row else {}
            finally:
                conn.close()

    def get_recent_commands(self, limit: int = 25) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM control_commands ORDER BY id DESC LIMIT ?", (int(limit),)
                ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def upsert_anomaly(
        self,
        *,
        fingerprint: str,
        engine: str,
        severity: str,
        code: str,
        title: str,
        root_cause: str,
        suggested_action: str,
        source: str = "orchestrator",
        pending_notify: bool = False,
    ) -> tuple[dict[str, Any], str | None]:
        """Insert or update an active anomaly. Returns (row_dict, 'NEW' | 'ESCALATED' | None)."""
        sev = severity.upper()
        now_iso = utc_now_iso()
        event_type: str | None = None

        with self._lock:
            conn = self._connect()
            try:
                existing = conn.execute(
                    "SELECT * FROM anomalies WHERE fingerprint = ?", (fingerprint,)
                ).fetchone()

                if existing is None:
                    event_type = "NEW"
                    conn.execute(
                        """
                        INSERT INTO anomalies (
                            fingerprint, engine, severity, code, title, root_cause,
                            suggested_action, active, occurrences, first_seen_at, last_seen_at,
                            source, pending_notify
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?)
                        """,
                        (
                            fingerprint,
                            engine,
                            sev,
                            code,
                            title[:200],
                            root_cause[:600],
                            suggested_action[:400],
                            now_iso,
                            now_iso,
                            source,
                            1 if pending_notify else 0,
                        ),
                    )
                else:
                    was_active = int(existing["active"] or 0) == 1
                    old_sev = str(existing["severity"] or "INFO").upper()
                    if not was_active:
                        event_type = "NEW"
                    elif _SEVERITY_RANK.get(sev, 1) > _SEVERITY_RANK.get(old_sev, 1):
                        event_type = "ESCALATED"

                    mark_notify = 1 if (pending_notify and event_type in {"NEW", "ESCALATED"}) else int(existing["pending_notify"] or 0)
                    conn.execute(
                        """
                        UPDATE anomalies
                        SET engine = ?, severity = ?, code = ?, title = ?,
                            root_cause = ?, suggested_action = ?,
                            active = 1,
                            occurrences = occurrences + 1,
                            first_seen_at = CASE WHEN active = 0 THEN ? ELSE first_seen_at END,
                            last_seen_at = ?,
                            source = ?,
                            pending_notify = ?
                        WHERE fingerprint = ?
                        """,
                        (
                            engine,
                            sev,
                            code,
                            title[:200],
                            root_cause[:600],
                            suggested_action[:400],
                            now_iso,
                            now_iso,
                            source,
                            mark_notify,
                            fingerprint,
                        ),
                    )

                conn.commit()
                row = conn.execute(
                    "SELECT * FROM anomalies WHERE fingerprint = ?", (fingerprint,)
                ).fetchone()
                return (dict(row) if row else {}, event_type)
            finally:
                conn.close()

    def pop_pending_notify_anomalies(self) -> list[dict[str, Any]]:
        """Atomically fetch and clear active anomalies flagged with pending_notify=1."""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT * FROM anomalies WHERE active = 1 AND COALESCE(pending_notify, 0) = 1 ORDER BY id ASC"
                ).fetchall()
                if rows:
                    ids = [int(r["id"]) for r in rows]
                    placeholders = ",".join("?" for _ in ids)
                    conn.execute(
                        f"UPDATE anomalies SET pending_notify = 0 WHERE id IN ({placeholders})",
                        ids,
                    )
                    conn.commit()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def resolve_anomalies_by_filter(
        self,
        *,
        engine: str | None = None,
        codes: set[str] | None = None,
        include_sources: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Resolve active anomalies matching optional engine/codes/source filters."""
        now_iso = utc_now_iso()
        norm_eng = normalize_engine_name(engine) if (engine and engine not in {"all", "bridge"}) else engine
        resolved: list[dict[str, Any]] = []
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT * FROM anomalies WHERE active = 1").fetchall()
                for r in rows:
                    r_eng = str(r["engine"] or "").lower()
                    r_code = str(r["code"] or "").upper()
                    r_src = str(r["source"] or "orchestrator").lower()
                    if norm_eng is not None and r_eng != norm_eng:
                        continue
                    if codes is not None and r_code not in codes:
                        continue
                    if include_sources is not None and r_src not in include_sources:
                        continue
                    conn.execute(
                        "UPDATE anomalies SET active = 0, pending_notify = 0, last_seen_at = ? WHERE id = ?",
                        (now_iso, r["id"]),
                    )
                    d = dict(r)
                    d["active"] = 0
                    d["pending_notify"] = 0
                    d["last_seen_at"] = now_iso
                    resolved.append(d)
                if resolved:
                    conn.commit()
                return resolved
            finally:
                conn.close()

    def resolve_anomaly(self, identifier: str | int) -> dict[str, Any] | None:
        now_iso = utc_now_iso()
        with self._lock:
            conn = self._connect()
            try:
                if isinstance(identifier, int) or (isinstance(identifier, str) and identifier.isdigit()):
                    row = conn.execute(
                        "SELECT * FROM anomalies WHERE id = ? AND active = 1", (int(identifier),)
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT * FROM anomalies WHERE fingerprint = ? AND active = 1", (str(identifier),)
                    ).fetchone()
                if row is None:
                    return None
                conn.execute(
                    "UPDATE anomalies SET active = 0, last_seen_at = ? WHERE id = ?",
                    (now_iso, row["id"]),
                )
                conn.commit()
                updated = conn.execute("SELECT * FROM anomalies WHERE id = ?", (row["id"],)).fetchone()
                return dict(updated) if updated else None
            finally:
                conn.close()

    def resolve_absent_anomalies(
        self,
        active_fingerprints: set[str],
        preserve_codes: set[str] | None = None,
        bot_event_ttl_sec: float = 300.0,
    ) -> list[dict[str, Any]]:
        preserve = preserve_codes or set()
        now_iso = utc_now_iso()
        now_ep = time.time()
        resolved: list[dict[str, Any]] = []
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT * FROM anomalies WHERE active = 1").fetchall()
                for r in rows:
                    fp = str(r["fingerprint"] or "")
                    code = str(r["code"] or "")
                    source = str(r["source"] or "orchestrator")
                    if fp in active_fingerprints or code in preserve:
                        continue
                    if source == "bot_event":
                        last_seen_raw = r["last_seen_at"]
                        if last_seen_raw:
                            try:
                                import datetime as _dt
                                age = now_ep - _dt.datetime.fromisoformat(
                                    str(last_seen_raw).replace("Z", "+00:00")
                                ).timestamp()
                                if age < bot_event_ttl_sec:
                                    continue
                            except ValueError:
                                pass
                    conn.execute(
                        "UPDATE anomalies SET active = 0, pending_notify = 0, last_seen_at = ? WHERE id = ?",
                        (now_iso, r["id"]),
                    )
                    d = dict(r)
                    d["active"] = 0
                    d["pending_notify"] = 0
                    d["last_seen_at"] = now_iso
                    resolved.append(d)
                if resolved:
                    conn.commit()
                return resolved
            finally:
                conn.close()

    def get_anomalies(self, active_only: bool = True, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                if active_only:
                    rows = conn.execute(
                        "SELECT * FROM anomalies WHERE active = 1 ORDER BY CASE severity WHEN 'CRITICAL' THEN 0 WHEN 'WARN' THEN 1 ELSE 2 END, last_seen_at DESC LIMIT ?",
                        (int(limit),),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM anomalies ORDER BY active DESC, last_seen_at DESC LIMIT ?",
                        (int(limit),),
                    ).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()

    def compute_aggregated_risk(
        self,
        control_plane: dict[str, Any] | None = None,
        heartbeats: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        cp = control_plane if control_plane is not None else self.get_control_plane()
        hbs = heartbeats if heartbeats is not None else self.get_heartbeats()

        total_realized = 0.0
        total_floating = 0.0
        per_engine: dict[str, dict[str, float]] = {}

        for eng in ("btc", "gold", "deriv"):
            hb = hbs.get(eng, {})
            realized = float(hb.get("daily_realized_pnl_usd") or 0.0)
            floating = float(hb.get("floating_pnl_usd") or 0.0)
            eng_total = round(realized + floating, 2)
            eng_dd = round(max(0.0, -eng_total), 2)
            total_realized += realized
            total_floating += floating
            per_engine[eng] = {
                "daily_realized_pnl_usd": round(realized, 2),
                "floating_pnl_usd": round(floating, 2),
                "total_daily_pnl_usd": eng_total,
                "drawdown_usd": eng_dd,
            }

        total_daily_pnl = round(total_realized + total_floating, 2)
        daily_dd = round(max(0.0, -total_daily_pnl), 2)
        max_daily_dd = float(cp.get("max_daily_dd_usd") or self.max_daily_dd_usd)
        max_engine_dd = float(cp.get("max_engine_dd_usd") or self.max_engine_dd_usd)
        dd_util = round((daily_dd / max_daily_dd) * 100.0, 1) if max_daily_dd > 0 else 0.0

        return {
            "daily_realized_pnl_usd": round(total_realized, 2),
            "floating_pnl_usd": round(total_floating, 2),
            "total_daily_pnl_usd": total_daily_pnl,
            "daily_drawdown_usd": daily_dd,
            "max_daily_dd_usd": round(max_daily_dd, 2),
            "max_engine_dd_usd": round(max_engine_dd, 2),
            "dd_utilization_pct": dd_util,
            "per_engine": per_engine,
        }

    def get_health_payload(self) -> dict[str, Any]:
        cp = self.get_control_plane()
        hbs = self.get_heartbeats()
        risk = self.compute_aggregated_risk(cp, hbs)
        anomalies = self.get_anomalies(active_only=True)
        commands = self.get_recent_commands(limit=25)
        return {
            "control_plane": cp,
            "heartbeats": hbs,
            "aggregated_risk": risk,
            "active_anomalies": anomalies,
            "commands": commands,
        }
