"""Shared read-only SQLite, systemd health, and log tail helpers."""

from __future__ import annotations

import asyncio
import datetime as dt
import os
import re
import sqlite3
import time
from pathlib import Path

import psutil

from backend.models import LogEntry, ServiceHealth

# Cache psutil.Process instances keyed by PID so cpu_percent() returns real deltas.
_PROC_CACHE: dict[int, psutil.Process] = {}


def open_sqlite_ro(db_path: Path) -> sqlite3.Connection:
    """Open SQLite in strict non-blocking read-only mode."""
    if not db_path.exists():
        raise sqlite3.OperationalError(f"Database not found: {db_path}")
    resolved = db_path.resolve()
    conn = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True, timeout=2.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON;")
    return conn


def compute_max_drawdown_pct(pnl_series: list[float], initial_capital: float = 1000.0) -> float:
    """Compute maximum drawdown percentage from chronological trade PnL series."""
    if not pnl_series:
        return 0.0
    equity = initial_capital if initial_capital > 0 else 1000.0
    peak = equity
    max_dd = 0.0
    for pnl in pnl_series:
        equity += pnl
        if equity > peak:
            peak = equity
        if peak > 0:
            dd = ((peak - equity) / peak) * 100.0
            if dd > max_dd:
                max_dd = dd
    return round(max_dd, 2)


def iso_from_epoch(ts: float | int | None) -> str:
    """Convert Unix epoch seconds to ISO-8601 UTC string."""
    if ts is None:
        return ""
    try:
        val = float(ts)
        if val <= 0:
            return ""
        return dt.datetime.fromtimestamp(val, tz=dt.timezone.utc).isoformat()
    except (ValueError, OSError, OverflowError):
        return str(ts)


async def collect_systemd_health(service_name: str, killswitch_flag: Path) -> ServiceHealth:
    """Read systemd unit state, PID, CPU%, RAM MB, and uptime without root."""
    killswitch_active = killswitch_flag.exists()
    active_state = "unknown"
    sub_state = "unknown"
    pid: int | None = None

    try:
        proc = await asyncio.create_subprocess_exec(
            "systemctl",
            "show",
            service_name,
            "--property=ActiveState,SubState,MainPID",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.5)
        props: dict[str, str] = {}
        for line in stdout.decode("utf-8", errors="replace").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                props[k.strip()] = v.strip()
        active_state = props.get("ActiveState", "unknown")
        sub_state = props.get("SubState", "unknown")
        raw_pid = int(props.get("MainPID", "0") or "0")
        pid = raw_pid if raw_pid > 0 else None
    except Exception:
        pass

    cpu_percent = 0.0
    ram_mb = 0.0
    uptime_seconds = 0

    if pid is not None:
        try:
            ps_proc = _PROC_CACHE.get(pid)
            if ps_proc is None:
                ps_proc = psutil.Process(pid)
                ps_proc.cpu_percent(interval=None)
                _PROC_CACHE[pid] = ps_proc
            cpu_percent = round(ps_proc.cpu_percent(interval=None), 2)
            ram_mb = round(ps_proc.memory_info().rss / (1024.0 * 1024.0), 1)
            uptime_seconds = max(0, int(time.time() - ps_proc.create_time()))
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            _PROC_CACHE.pop(pid, None)
            pid = None
    else:
        # Prune stale PIDs when service is down
        if len(_PROC_CACHE) > 24:
            _PROC_CACHE.clear()

    return ServiceHealth(
        service_name=service_name,
        active_state=active_state,
        sub_state=sub_state,
        pid=pid,
        cpu_percent=cpu_percent,
        ram_mb=ram_mb,
        uptime_seconds=uptime_seconds,
        killswitch_active=killswitch_active,
    )


def _infer_log_level(line: str) -> str:
    upper = line.upper()
    if any(tok in upper for tok in ("ERROR", "EXCEPTION", "TRACEBACK", "CRITICAL", "TIMEOUTERROR", "FAILED")):
        return "ERROR"
    if any(tok in upper for tok in ("WARN", "RETRY", "EXPIRED", "NOT_FOUND")):
        return "WARN"
    return "INFO"


_ISO_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)")


def tail_file_logs(log_path: Path | None, bot_id: str, limit: int = 50) -> list[LogEntry]:
    """Read only the last ~96KB of a log file so multi-GB logs never stall the server."""
    if log_path is None or not log_path.is_file():
        return []
    try:
        size = log_path.stat().st_size
        read_bytes = min(size, 96 * 1024)
        with log_path.open("rb") as fh:
            if size > read_bytes:
                fh.seek(-read_bytes, os.SEEK_END)
            raw = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if size > 96 * 1024 and lines:
        lines = lines[1:]  # Drop potentially truncated first line

    # Prefer surfacing errors + recent lines up to limit
    recent = lines[-max(limit * 3, 120):]
    parsed: list[LogEntry] = []
    for ln in recent[-limit:]:
        ts_match = _ISO_PREFIX_RE.match(ln)
        ts = ts_match.group(1) if ts_match else ""
        level = _infer_log_level(ln)
        parsed.append(
            LogEntry(
                bot=bot_id,  # type: ignore[arg-type]
                level=level,  # type: ignore[arg-type]
                timestamp=ts,
                message=ln[:400],
                source=log_path.name,
            )
        )
    return list(reversed(parsed))


async def tail_journal_logs(service_name: str, bot_id: str, limit: int = 50) -> list[LogEntry]:
    """Tail systemd journal entries, filtering repetitive 1s MT5 polling noise."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "journalctl",
            "-u",
            service_name,
            "-n",
            str(limit * 4),
            "--no-pager",
            "-o",
            "short-iso",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.5)
        raw_lines = stdout.decode("utf-8", errors="replace").splitlines()
    except Exception:
        return []

    filtered: list[str] = []
    for ln in raw_lines:
        if not ln.strip() or ln.startswith("-- "):
            continue
        # Suppress repetitive 200 OK polling lines unless there is an error
        if '"GET /mt5/commands HTTP/1.1" 200' in ln or '"POST /mt5/telemetry HTTP/1.1" 200' in ln:
            continue
        filtered.append(ln.strip())

    # If everything was filtered out, keep the last few lines so heartbeat is visible
    if not filtered:
        filtered = [ln.strip() for ln in raw_lines[-10:] if ln.strip() and not ln.startswith("-- ")]

    entries: list[LogEntry] = []
    for ln in filtered[-limit:]:
        ts_match = _ISO_PREFIX_RE.match(ln)
        ts = ts_match.group(1) if ts_match else ""
        entries.append(
            LogEntry(
                bot=bot_id,  # type: ignore[arg-type]
                level=_infer_log_level(ln),  # type: ignore[arg-type]
                timestamp=ts,
                message=ln[:400],
                source="journald",
            )
        )
    return list(reversed(entries))
