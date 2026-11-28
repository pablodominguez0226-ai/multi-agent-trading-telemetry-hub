#!/usr/bin/env python3
"""Unified 3D Trading Hub Gateway & Static Server (Port 4173).

Serves the Vite production build in `dist/` and proxies/normalizes live telemetry
for all 3 trading rooms under a single origin without CORS issues:
  - GET /api/btc/state   -> http://127.0.0.1:8008/api/state
  - GET /api/synth/state -> http://127.0.0.1:8012/api/office-state
  - GET /api/gold/state  -> read-only URI SQLite query on gold_trades.db
"""

from __future__ import annotations

import json
import mimetypes
import os
import sqlite3
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent
DIST_DIR = BASE_DIR / "dist"


def _load_dotenv(env_path: Path) -> None:
    """Load key=value pairs from .env without overriding process environment."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_dotenv(BASE_DIR / ".env")

HUB_HOST = os.getenv("HUB_HOST", "0.0.0.0")
HUB_PORT = int(os.getenv("HUB_PORT", "4173"))

BTC_UPSTREAM_URL = os.getenv("BTC_UPSTREAM_URL", "http://127.0.0.1:8008/api/state")
SYNTH_UPSTREAM_URL = os.getenv("SYNTH_UPSTREAM_URL", "http://127.0.0.1:8012/api/office-state")
GOLD_DB_PATH = os.getenv("GOLD_DB_PATH") or str(BASE_DIR.parent / "oro" / "data" / "gold_trades.db")
SYNTH_DB_PATH = os.getenv("SYNTH_DB_PATH") or str(BASE_DIR.parent / "synth_hunter" / "synth_orders.db")

GOLD_RO_URI = f"file:{GOLD_DB_PATH}?mode=ro"
SYNTH_RO_URI = f"file:{SYNTH_DB_PATH}?mode=ro"
SYNTH_LOT_SIZE = float(os.getenv("SYNTH_LOT_SIZE", "0.20"))
SYNTH_INITIAL_CAPITAL_USD = float(os.getenv("SYNTH_INITIAL_CAPITAL_USD", "0.0"))
GOLD_INITIAL_CAPITAL_USD = float(os.getenv("GOLD_INITIAL_CAPITAL_USD", "0.0"))

mimetypes.init()
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


def _fetch_json(url: str, timeout: float = 2.5) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Upstream JSON payload is not an object")
        return data


def _map_btc_agent_status(raw_status: str, engine_status: str) -> str:
    eng = str(engine_status or "").upper()
    if eng in ("CIRCUIT_BREAKER", "PAUSED"):
        return "paused"
    st = str(raw_status or "").upper()
    if st in ("ANALYZING", "OPTIMIZING", "EXECUTING", "WORKING", "ACTIVE", "AUDITING"):
        return "working"
    if st in ("SHIELD", "SHIELD_ACTIVE", "PROTECTING"):
        return "shield_active"
    if st in ("PAUSED", "SLEEPING"):
        return "paused"
    return "idle"


def _normalize_btc_state() -> dict[str, Any]:
    now_ts = int(time.time())
    agent_accents = {
        "smc": "#38bdf8",
        "liq": "#a855f7",
        "exec": "#10b981",
        "risk": "#f97316",
        "cio_audit": "#f59e0b",
        "manager": "#fb923c",
        "div": "#ec4899",
        "macro": "#eab308",
        "hedging": "#06b6d4",
    }
    agent_roles = {
        "smc": "Order Blocks & FVG",
        "liq": "Liquidation Clusters",
        "exec": "Maker Execution",
        "risk": "Hard Stop & Circuit",
        "cio_audit": "Confluence Auditor",
        "manager": "Lead Quant Optimizer",
        "div": "RSI & CVD Divergences",
        "macro": "OI & Funding Macro",
        "hedging": "Spot-Futures Hedge",
    }

    try:
        raw = _fetch_json(BTC_UPSTREAM_URL, timeout=2.5)
    except Exception as exc:
        return {
            "room": "btc",
            "title": "BTC QUANT LAB",
            "symbol": "BTCUSDT",
            "system_status": "PAUSED",
            "raw_status": "OFFLINE",
            "price": 0.0,
            "updated_at": now_ts,
            "error": str(exc),
            "metrics": {
                "rr_ratio": 1.65,
                "score": 0.0,
                "threshold": 50.0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "total_trades": 0,
                "active_count": 0,
                "pending_count": 0,
                "playbook": "STANDBY",
                "news_state": "NORMAL",
                "balance_usd": 0.0,
                "initial_balance_usd": 0.0,
                "realized_pnl_usd": 0.0,
                "floating_pnl_usd": 0.0,
                "net_pnl_usd": 0.0,
                "pnl_pct": 0.0,
            },
            "agents": [
                {
                    "id": "btc_offline",
                    "name": "BTC Telemetry",
                    "role": "Port 8008",
                    "status": "paused",
                    "thought": "Esperando latido del backend cuantitativo BTC.",
                    "metric": "OFFLINE",
                    "accent": "#f97316",
                }
            ],
            "operations": [],
            "radar": [],
        }

    engine_status = str(raw.get("engine_status") or "SCANNING").upper()
    hb_alert = bool(raw.get("heartbeat_alert"))
    if engine_status in ("CIRCUIT_BREAKER", "COOLDOWN", "PAUSED") or hb_alert or engine_status == "ERROR":
        system_status = "PAUSED"
    else:
        system_status = "ACTIVE"

    raw_agents = raw.get("agents") or {}
    agents_out: list[dict[str, Any]] = []
    for aid, info in raw_agents.items():
        if not isinstance(info, dict):
            continue
        if info.get("category") == "career":
            continue
        agents_out.append(
            {
                "id": str(info.get("agent_id") or aid),
                "name": str(info.get("display_name") or aid),
                "role": agent_roles.get(aid, "Quant Specialist"),
                "status": _map_btc_agent_status(info.get("status", "IDLE"), engine_status),
                "thought": str(info.get("dialogue") or "Monitoreando BTCUSDT en vivo."),
                "metric": str(info.get("metric") or raw.get("active_playbook") or "--"),
                "accent": agent_accents.get(aid, "#f97316"),
            }
        )

    operations: list[dict[str, Any]] = []
    btc_price = float(raw.get("btc_price") or 0.0)
    active_pos = raw.get("active_position")
    unrealized_pnl = 0.0
    if isinstance(active_pos, dict) and active_pos.get("entry_price"):
        side = str(active_pos.get("side") or "LONG").upper()
        entry = float(active_pos["entry_price"])
        sl = float(active_pos.get("stop_loss") or entry)
        tp = float(active_pos.get("take_profit") or entry)
        is_long = side in ("LONG", "BUY")
        size_btc = float(active_pos.get("size_btc") or 0.0)
        if active_pos.get("unrealized_pnl_usd") is not None:
            unrealized_pnl = float(active_pos["unrealized_pnl_usd"])
        elif raw.get("unrealized_pnl_usd") is not None:
            unrealized_pnl = float(raw["unrealized_pnl_usd"])
        elif size_btc > 0 and btc_price > 0:
            unrealized_pnl = ((btc_price - entry) if is_long else (entry - btc_price)) * size_btc
        tp_dist = (tp - entry) if is_long else (entry - tp)
        risk_dist = abs(entry - sl)
        rr = round(tp_dist / risk_dist, 2) if risk_dist > 0 and tp_dist > 0 else float(raw.get("rr_ratio") or 1.65)
        tp_prog = 0.0
        if tp_dist > 0 and btc_price > 0:
            raw_p = ((btc_price - entry) / tp_dist) if is_long else ((entry - btc_price) / tp_dist)
            tp_prog = round(max(-100.0, min(100.0, raw_p * 100.0)), 1)
        locked_pct = 0.0
        if tp_dist > 0:
            lock_dist = (sl - entry) if is_long else (entry - sl)
            if lock_dist > 0:
                locked_pct = round(min(100.0, (lock_dist / tp_dist) * 100.0), 1)
        operations.append(
            {
                "id": 1,
                "symbol": "BTCUSDT",
                "order_type": f"{side} POS",
                "status": "ACTIVE",
                "entry_price": round(entry, 2),
                "sl_price": round(sl, 2),
                "current_sl": round(sl, 2),
                "tp_price": round(tp, 2),
                "current_price": round(btc_price, 2),
                "rr_ratio": rr,
                "score": round(float(active_pos.get("confluence_score") or raw.get("current_score") or 0.0), 1),
                "tp_progress_pct": tp_prog,
                "locked_profit_pct": locked_pct,
                "profit_lock_active": locked_pct > 0,
                "zone_source": str(raw.get("active_playbook") or "CONFLUENCE"),
            }
        )

    current_balance = float(raw.get("current_balance") if raw.get("current_balance") is not None else 1000.0)
    if raw.get("realized_pnl_usd") is not None:
        realized_pnl = float(raw["realized_pnl_usd"])
    elif raw.get("net_pnl_usd") is not None:
        realized_pnl = float(raw["net_pnl_usd"])
    else:
        realized_pnl = 0.0

    if raw.get("initial_balance") is not None:
        initial_balance = float(raw["initial_balance"])
    elif raw.get("current_balance") is not None and raw.get("net_pnl_usd") is not None:
        initial_balance = round(current_balance - realized_pnl, 2)
    else:
        initial_balance = 1000.0

    realized_pnl_usd = round(realized_pnl, 2)
    floating_pnl_usd = round(unrealized_pnl, 2)
    net_pnl_usd = round(realized_pnl + unrealized_pnl, 2)
    current_equity = round(current_balance + unrealized_pnl, 2)
    pnl_pct = round((net_pnl_usd / initial_balance) * 100.0, 2) if initial_balance > 0 else 0.0

    last_eval = raw.get("last_evaluation") or {}
    return {
        "room": "btc",
        "title": "BTC QUANT LAB",
        "symbol": "BTCUSDT",
        "system_status": system_status,
        "raw_status": engine_status,
        "price": round(btc_price, 2),
        "updated_at": int(raw.get("timestamp") or now_ts),
        "metrics": {
            "rr_ratio": round(float(raw.get("rr_ratio") or 1.65), 2),
            "score": round(float(raw.get("current_score") or 0.0), 1),
            "threshold": round(float(raw.get("entry_threshold") or 50.0), 1),
            "win_rate": round(float(raw.get("win_rate_global") or 0.0), 1),
            "profit_factor": round(float(raw.get("profit_factor") or 0.0), 2),
            "total_trades": int(raw.get("total_trades") or 0),
            "active_count": len(operations),
            "pending_count": 0,
            "playbook": str(raw.get("active_playbook") or "SCANNING"),
            "news_state": str(raw.get("news_state") or "NORMAL"),
            "status_reason": str(raw.get("status_reason") or last_eval.get("reason") or ""),
            "balance_usd": current_equity,
            "initial_balance_usd": round(initial_balance, 2),
            "realized_pnl_usd": realized_pnl_usd,
            "floating_pnl_usd": floating_pnl_usd,
            "net_pnl_usd": net_pnl_usd,
            "pnl_pct": pnl_pct,
        },
        "agents": agents_out,
        "operations": operations,
        "radar": [],
    }


def _synth_ro_fallback(error_reason: str) -> dict[str, Any]:
    """Read-only SQLite fallback if synth_hunter (:8012) hasn't been restarted yet."""
    now_ts = int(time.time())
    conn = None
    try:
        conn = sqlite3.connect(SYNTH_RO_URI, uri=True, timeout=1.0)
        conn.execute("PRAGMA query_only = ON")
        paused_row = conn.execute("SELECT value FROM bot_settings WHERE key = 'trading_paused'").fetchone()
        mt5_row = conn.execute("SELECT value FROM bot_settings WHERE key = 'mt5_auto'").fetchone()
        telemetry_row = conn.execute(
            "SELECT value FROM bot_settings WHERE key = 'mt5_telemetry_json'"
        ).fetchone()
        is_paused = bool(paused_row and paused_row[0] == "1")
        mt5_enabled = not (mt5_row and mt5_row[0] == "0")
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM pending_setups GROUP BY status").fetchall())
        won = int(counts.get("WON", 0))
        lost = int(counts.get("LOST", 0)) + int(counts.get("SLIPPAGE_SL", 0))
        closed = won + lost
        win_rate = round((won / closed) * 100.0, 1) if closed > 0 else 0.0

        closed_rows = conn.execute(
            """
            SELECT order_type, entry_price, sl_price, COALESCE(current_sl, sl_price), tp_price, status
            FROM pending_setups
            WHERE status IN ('WON', 'LOST', 'SLIPPAGE_SL', 'CLOSED', 'CLOSED_MT5')
            """
        ).fetchall()
        realized_pnl = 0.0
        for otype, entry, sl_i, curr_sl, tp, st in closed_rows:
            is_buy = "BUY" in str(otype or "").upper()
            eff_sl = float(curr_sl if curr_sl is not None else sl_i)
            if st == "WON":
                pts = (float(tp) - float(entry)) if is_buy else (float(entry) - float(tp))
            else:
                pts = (eff_sl - float(entry)) if is_buy else (float(entry) - eff_sl)
            realized_pnl += pts * SYNTH_LOT_SIZE
        realized_pnl_usd = round(realized_pnl, 2)
        floating_pnl_usd = 0.0
        net_pnl_usd = realized_pnl_usd
        gross_profit_usd = realized_pnl_usd
        swap_usd = 0.0

        if telemetry_row and telemetry_row[0]:
            try:
                tel = json.loads(telemetry_row[0])
                if isinstance(tel, dict):
                    realized_pnl_usd = round(float(tel.get("realized_pnl_usd", realized_pnl_usd)), 2)
                    floating_pnl_usd = round(float(tel.get("floating_pnl_usd", 0.0)), 2)
                    net_pnl_usd = round(float(tel.get("net_pnl_usd", realized_pnl_usd + floating_pnl_usd)), 2)
                    gross_profit_usd = round(float(tel.get("gross_profit_usd", realized_pnl_usd)), 2)
                    swap_usd = round(float(tel.get("swap_usd", 0.0)), 2)
                    if tel.get("win_rate_pct") is not None:
                        win_rate = round(float(tel["win_rate_pct"]), 2)
                    if tel.get("closed_trades") is not None:
                        closed = int(tel["closed_trades"])
            except (ValueError, TypeError, json.JSONDecodeError):
                pass

        synth_pnl_pct = (
            round((net_pnl_usd / SYNTH_INITIAL_CAPITAL_USD) * 100.0, 2)
            if SYNTH_INITIAL_CAPITAL_USD > 0
            else 0.0
        )

        rows = conn.execute(
            """
            SELECT id, symbol, order_type, entry_price, sl_price, COALESCE(current_sl, sl_price), tp_price, status, score, zone_source, created_at
            FROM pending_setups
            WHERE status IN ('PENDING', 'TRIGGERED', 'FILLED')
            ORDER BY id ASC
            """
        ).fetchall()
        ops = []
        for row_id, sym, otype, entry, sl_i, curr_sl, tp, st, score, zsrc, created in rows:
            is_buy = "BUY" in str(otype).upper()
            risk = (entry - sl_i) if is_buy else (sl_i - entry)
            rew = (tp - entry) if is_buy else (entry - tp)
            rr = round(rew / risk, 2) if risk > 0 and rew > 0 else 0.0
            locked = 0.0
            if rew > 0:
                ld = (curr_sl - entry) if is_buy else (entry - curr_sl)
                if ld > 0:
                    locked = round(min(100.0, (ld / rew) * 100.0), 1)
            ops.append(
                {
                    "id": int(row_id),
                    "symbol": str(sym),
                    "order_type": str(otype),
                    "status": "TRIGGERED" if st == "FILLED" else str(st),
                    "entry_price": round(float(entry), 4),
                    "sl_price": round(float(sl_i), 4),
                    "current_sl": round(float(curr_sl), 4),
                    "tp_price": round(float(tp), 4),
                    "current_price": None,
                    "rr_ratio": rr,
                    "score": score,
                    "zone_source": zsrc or "OB",
                    "created_at": created,
                    "tp_progress_pct": 0.0,
                    "locked_profit_pct": locked,
                    "profit_lock_active": locked > 0.0,
                }
            )
        st_label = "PAUSED" if is_paused else "ACTIVE"
        agent_st = "paused" if is_paused else "working"
        return {
            "room": "synth",
            "title": "BOOM & CRASH ARENA",
            "symbol": "SYNTH",
            "system_status": st_label,
            "raw_status": f"{st_label}_DB_FALLBACK",
            "price": ops[0]["entry_price"] if ops else 0.0,
            "updated_at": now_ts,
            "metrics": {
                "rr_ratio": round(sum(o["rr_ratio"] for o in ops) / len(ops), 2) if ops else 1.8,
                "score": max((o["score"] or 0 for o in ops), default=0),
                "threshold": 75.0,
                "win_rate": win_rate,
                "win_rate_pct": win_rate,
                "profit_factor": 0.0,
                "total_trades": closed,
                "active_count": sum(1 for o in ops if o["status"] == "TRIGGERED"),
                "pending_count": sum(1 for o in ops if o["status"] == "PENDING"),
                "playbook": "OB_MURREY_FVG",
                "news_state": "MT5_AUTO" if mt5_enabled else "MT5_MANUAL",
                "realized_pnl_usd": realized_pnl_usd,
                "floating_pnl_usd": floating_pnl_usd,
                "net_pnl_usd": net_pnl_usd,
                "gross_profit_usd": gross_profit_usd,
                "swap_usd": swap_usd,
                "pnl_pct": synth_pnl_pct,
            },
            "agents": [
                {
                    "id": "radar_quant",
                    "name": "Radar Quant",
                    "role": "Order Blocks & M15/H1",
                    "status": agent_st,
                    "thought": "Sincronizando radar desde SQLite (reinicia synth-hunter para live cache).",
                    "metric": "8 índices",
                    "accent": "#10b981",
                },
                {
                    "id": "limit_strategist",
                    "name": "Estratega Limit",
                    "role": "Setups & Scoring",
                    "status": agent_st,
                    "thought": f"{sum(1 for o in ops if o['status'] == 'PENDING')} órdenes LIMIT activas en libro.",
                    "metric": f"WR {win_rate}%",
                    "accent": "#34d399",
                },
                {
                    "id": "profit_lock_guardian",
                    "name": "Guardián Profit-Lock",
                    "role": "Structural Trailing SL",
                    "status": "paused" if is_paused else ("shield_active" if any(o["profit_lock_active"] for o in ops) else "working"),
                    "thought": "Listo para blindar SL estructural al superar 45% hacia TP.",
                    "metric": "Trigger 45% TP",
                    "accent": "#ef4444",
                },
                {
                    "id": "mt5_bridge",
                    "name": "Puente MT5",
                    "role": "Order Queue & Sync",
                    "status": agent_st,
                    "thought": f"Bridge {'AUTO' if mt5_enabled else 'MANUAL'} conectado a cola.",
                    "metric": "AUTO" if mt5_enabled else "MANUAL",
                    "accent": "#22c55e",
                },
            ],
            "operations": ops,
            "radar": [],
        }
    except Exception:
        return {
            "room": "synth",
            "title": "BOOM & CRASH ARENA",
            "symbol": "SYNTH",
            "system_status": "PAUSED",
            "raw_status": "OFFLINE",
            "price": 0.0,
            "updated_at": now_ts,
            "error": error_reason,
            "metrics": {
                "rr_ratio": 1.8,
                "score": 0,
                "threshold": 75.0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "total_trades": 0,
                "active_count": 0,
                "pending_count": 0,
                "playbook": "OB_MURREY_FVG",
                "news_state": "OFFLINE",
                "realized_pnl_usd": 0.0,
                "floating_pnl_usd": 0.0,
                "net_pnl_usd": 0.0,
                "pnl_pct": 0.0,
            },
            "agents": [],
            "operations": [],
            "radar": [],
        }
    finally:
        if conn is not None:
            conn.close()


def _normalize_synth_state() -> dict[str, Any]:
    now_ts = int(time.time())
    accents = {
        "radar_quant": "#10b981",
        "limit_strategist": "#34d399",
        "profit_lock_guardian": "#ef4444",
        "mt5_bridge": "#22c55e",
    }
    try:
        raw = _fetch_json(SYNTH_UPSTREAM_URL, timeout=2.5)
    except Exception as exc:
        return _synth_ro_fallback(str(exc))

    ops = raw.get("operations") or []
    stats = raw.get("stats") or {}
    radar = raw.get("radar") or []
    agents_out = []
    for ag in raw.get("agents") or []:
        if not isinstance(ag, dict):
            continue
        aid = str(ag.get("id") or "agent")
        agents_out.append(
            {
                "id": aid,
                "name": str(ag.get("name") or aid),
                "role": str(ag.get("role") or ""),
                "status": str(ag.get("status") or "working"),
                "thought": str(ag.get("thought") or ""),
                "metric": str(ag.get("metric") or ""),
                "accent": accents.get(aid, "#10b981"),
            }
        )

    avg_rr = round(sum(float(o.get("rr_ratio") or 0) for o in ops) / len(ops), 2) if ops else 1.8
    top_score = max((int(o.get("score") or 0) for o in ops), default=0)
    ref_price = 0.0
    if radar and radar[0].get("price"):
        ref_price = float(radar[0]["price"])
    elif ops and ops[0].get("current_price"):
        ref_price = float(ops[0]["current_price"])

    realized_pnl_usd = round(
        float(
            raw.get("realized_pnl_usd")
            if raw.get("realized_pnl_usd") is not None
            else (stats.get("realized_pnl_usd") or 0.0)
        ),
        2,
    )
    floating_pnl_usd = round(
        float(
            raw.get("floating_pnl_usd")
            if raw.get("floating_pnl_usd") is not None
            else (stats.get("floating_pnl_usd") or 0.0)
        ),
        2,
    )
    net_pnl_raw = (
        raw.get("net_pnl_usd")
        if raw.get("net_pnl_usd") is not None
        else stats.get("net_pnl_usd")
    )
    net_pnl_usd = round(
        float(net_pnl_raw if net_pnl_raw is not None else (realized_pnl_usd + floating_pnl_usd)),
        2,
    )
    gross_profit_raw = (
        raw.get("gross_profit_usd")
        if raw.get("gross_profit_usd") is not None
        else stats.get("gross_profit_usd")
    )
    gross_profit_usd = round(
        float(gross_profit_raw if gross_profit_raw is not None else realized_pnl_usd),
        2,
    )
    swap_raw = raw.get("swap_usd") if raw.get("swap_usd") is not None else stats.get("swap_usd")
    swap_usd = round(float(swap_raw if swap_raw is not None else 0.0), 2)
    win_rate_raw = (
        raw.get("win_rate_pct")
        if raw.get("win_rate_pct") is not None
        else (
            stats.get("win_rate_pct")
            if stats.get("win_rate_pct") is not None
            else stats.get("win_rate")
        )
    )
    win_rate_pct = round(float(win_rate_raw if win_rate_raw is not None else 0.0), 2)
    synth_pnl_pct = (
        round((net_pnl_usd / SYNTH_INITIAL_CAPITAL_USD) * 100.0, 2)
        if SYNTH_INITIAL_CAPITAL_USD > 0
        else 0.0
    )

    return {
        "room": "synth",
        "title": "BOOM & CRASH ARENA",
        "symbol": "SYNTH",
        "system_status": str(raw.get("system_status") or "ACTIVE"),
        "raw_status": str(raw.get("system_status") or "ACTIVE"),
        "price": round(ref_price, 2),
        "updated_at": now_ts,
        "metrics": {
            "rr_ratio": avg_rr,
            "score": top_score,
            "threshold": 75.0,
            "win_rate": win_rate_pct,
            "win_rate_pct": win_rate_pct,
            "profit_factor": 0.0,
            "total_trades": int(stats.get("closed_trades") or 0),
            "active_count": int(stats.get("triggered") or 0),
            "pending_count": int(stats.get("pending") or 0),
            "playbook": "OB_MURREY_FVG",
            "news_state": "MT5_AUTO" if raw.get("mt5_auto_enabled", True) else "MT5_MANUAL",
            "realized_pnl_usd": realized_pnl_usd,
            "floating_pnl_usd": floating_pnl_usd,
            "net_pnl_usd": net_pnl_usd,
            "gross_profit_usd": gross_profit_usd,
            "swap_usd": swap_usd,
            "pnl_pct": synth_pnl_pct,
        },
        "agents": agents_out,
        "operations": ops,
        "radar": radar,
    }


def _normalize_gold_state() -> dict[str, Any]:
    """Lee gold_trades.db en modo estrictamente solo lectura sin bloquear gold-bot.service."""
    now_ts = int(time.time())
    conn = None
    try:
        conn = sqlite3.connect(GOLD_RO_URI, uri=True, timeout=1.0)
        conn.execute("PRAGMA query_only = ON")

        counts = dict(conn.execute("SELECT status, COUNT(*) FROM trades GROUP BY status").fetchall())
        closed_tp = int(counts.get("CLOSED_TP", 0))
        closed_sl = int(counts.get("CLOSED_SL", 0))
        closed_manual = int(counts.get("CLOSED_MANUAL", 0))
        closed_total = closed_tp + closed_sl + closed_manual
        win_rate = round((closed_tp / closed_total) * 100.0, 1) if closed_total > 0 else 0.0

        pnl_rows = conn.execute(
            "SELECT COALESCE(pnl_usd, 0.0), COALESCE(r_multiple, 0.0) FROM trades WHERE status IN ('CLOSED_TP', 'CLOSED_SL', 'CLOSED_MANUAL')"
        ).fetchall()
        gross_win = sum(float(p) for p, _ in pnl_rows if float(p) > 0)
        gross_loss = abs(sum(float(p) for p, _ in pnl_rows if float(p) < 0))
        realized_pnl = round(sum(float(p) for p, _ in pnl_rows), 2)
        open_pnl_row = conn.execute(
            "SELECT COALESCE(SUM(COALESCE(pnl_usd, 0.0)), 0.0) FROM trades WHERE status = 'ACTIVE'"
        ).fetchone()
        floating_pnl = round(float(open_pnl_row[0] or 0.0), 2) if open_pnl_row else 0.0
        net_pnl = round(realized_pnl + floating_pnl, 2)
        gold_pnl_pct = (
            round((net_pnl / GOLD_INITIAL_CAPITAL_USD) * 100.0, 2)
            if GOLD_INITIAL_CAPITAL_USD > 0
            else 0.0
        )
        profit_factor = round(gross_win / gross_loss, 2) if gross_loss > 0 else (round(gross_win, 2) if gross_win > 0 else 0.0)

        open_rows = conn.execute(
            """
            SELECT id, symbol, order_type, direction, status, entry_price, sl_price, tp_price,
                   atr_15m, macro_bias, reason, breakeven_notified, created_at
            FROM trades
            WHERE status IN ('SIGNAL_SENT', 'PENDING_PLACED', 'ACTIVE', 'CANCEL_REQUIRED')
            ORDER BY id DESC
            """
        ).fetchall()

        latest_row = conn.execute(
            """
            SELECT entry_price, macro_bias, reason, status, r_multiple
            FROM trades
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()

        operations: list[dict[str, Any]] = []
        any_be_shield = False
        latest_macro = int(latest_row[1]) if latest_row and latest_row[1] is not None else 0
        latest_reason = str(latest_row[2]) if latest_row and latest_row[2] else ""
        ref_price = float(latest_row[0]) if latest_row and latest_row[0] else 0.0

        for (
            row_id,
            sym,
            otype,
            direction,
            st,
            entry,
            sl,
            tp,
            atr_15m,
            macro_bias,
            reason,
            be_notified,
            created_at,
        ) in open_rows:
            is_long = str(direction).upper() == "LONG"
            risk_dist = abs(float(entry) - float(sl))
            rew_dist = abs(float(tp) - float(entry))
            rr = round(rew_dist / risk_dist, 2) if risk_dist > 0 else 1.65
            be_active = bool(be_notified) and st == "ACTIVE"
            if be_active:
                any_be_shield = True
            tp_prog = 60.6 if be_active else (10.0 if st == "ACTIVE" else 0.0)
            locked_pct = 1.0 if be_active else 0.0
            operations.append(
                {
                    "id": int(row_id),
                    "symbol": str(sym),
                    "order_type": str(otype).replace("_", " "),
                    "status": "TRIGGERED" if st == "ACTIVE" else str(st),
                    "entry_price": round(float(entry), 2),
                    "sl_price": round(float(sl), 2),
                    "current_sl": round(float(entry if be_active else sl), 2),
                    "tp_price": round(float(tp), 2),
                    "current_price": round(float(entry), 2),
                    "rr_ratio": rr,
                    "score": 85 if macro_bias != 0 else 72,
                    "tp_progress_pct": tp_prog,
                    "locked_profit_pct": locked_pct,
                    "profit_lock_active": be_active,
                    "zone_source": str(reason or "EMA20 15m + ATR(14)")[:42],
                }
            )

        active_count = int(counts.get("ACTIVE", 0))
        pending_count = int(counts.get("PENDING_PLACED", 0)) + int(counts.get("SIGNAL_SENT", 0))
        bias_label = "ALCISTA (+1)" if latest_macro > 0 else ("BAJISTA (-1)" if latest_macro < 0 else "NEUTRAL (0)")

        agents = [
            {
                "id": "gold_macro",
                "name": "Macro/Trend",
                "role": "DXY, US10Y 1H & News Shield",
                "status": "working",
                "thought": (
                    f"Sesgo macro XAUUSD: {bias_label}. "
                    + (latest_reason[:64] if latest_reason else "Vigilando correlación DXY/US10Y y calendario USD.")
                ),
                "metric": f"Bias: {bias_label}",
                "accent": "#fbbf24",
            },
            {
                "id": "gold_sniper",
                "name": "Entry Sniper",
                "role": "EMA20 15m & Anti-Chase",
                "status": "working",
                "thought": (
                    f"{pending_count} señales/LIMIT en espera | {active_count} activas en XAUUSD."
                    if (pending_count + active_count) > 0
                    else "Escaneando pullbacks EMA20 15m y breakouts ATR(14) en sesión NY."
                ),
                "metric": f"{pending_count} Pend | {active_count} Act",
                "accent": "#f59e0b",
            },
            {
                "id": "gold_risk",
                "name": "Risk Manager 1:1.65",
                "role": "1.5x ATR SL & BE 1.0R",
                "status": "shield_active" if any_be_shield else "working",
                "thought": (
                    "Break-Even 1.0R activado en posición abierta (riesgo neto $0)."
                    if any_be_shield
                    else f"Ratio fijo 1:1.65 (SL 1.5x / TP 2.6x ATR) | Cerradas: {closed_total}."
                ),
                "metric": f"R:R 1:1.65 | WR {win_rate}%",
                "accent": "#eab308",
            },
        ]

        return {
            "room": "gold",
            "title": "XAUUSD GOLD VAULT",
            "symbol": "XAUUSD",
            "system_status": "ACTIVE",
            "raw_status": "MONITORING",
            "price": round(ref_price, 2),
            "updated_at": now_ts,
            "metrics": {
                "rr_ratio": 1.65,
                "score": 82.0 if open_rows else 64.0,
                "threshold": 70.0,
                "win_rate": win_rate,
                "profit_factor": profit_factor,
                "total_trades": closed_total,
                "active_count": active_count,
                "pending_count": pending_count,
                "playbook": "DXY_US10Y_SNIPER",
                "news_state": "MACRO_GUARD",
                "realized_pnl_usd": realized_pnl,
                "floating_pnl_usd": floating_pnl,
                "net_pnl_usd": net_pnl,
                "pnl_pct": gold_pnl_pct,
            },
            "agents": agents,
            "operations": operations,
            "radar": [],
        }
    except Exception as exc:
        return {
            "room": "gold",
            "title": "XAUUSD GOLD VAULT",
            "symbol": "XAUUSD",
            "system_status": "PAUSED",
            "raw_status": "DB_UNAVAILABLE",
            "price": 0.0,
            "updated_at": now_ts,
            "error": str(exc),
            "metrics": {
                "rr_ratio": 1.65,
                "score": 0.0,
                "threshold": 70.0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "total_trades": 0,
                "active_count": 0,
                "pending_count": 0,
                "playbook": "DXY_US10Y_SNIPER",
                "news_state": "OFFLINE",
                "realized_pnl_usd": 0.0,
                "floating_pnl_usd": 0.0,
                "net_pnl_usd": 0.0,
                "pnl_pct": 0.0,
            },
            "agents": [
                {
                    "id": "gold_macro",
                    "name": "Macro/Trend",
                    "role": "DXY & US10Y 1H",
                    "status": "paused",
                    "thought": "Base gold_trades.db no disponible en este momento.",
                    "metric": "READ-ONLY",
                    "accent": "#fbbf24",
                },
                {
                    "id": "gold_sniper",
                    "name": "Entry Sniper",
                    "role": "EMA20 15m",
                    "status": "paused",
                    "thought": "Esperando lectura de XAUUSD.",
                    "metric": "--",
                    "accent": "#f59e0b",
                },
                {
                    "id": "gold_risk",
                    "name": "Risk Manager 1:1.65",
                    "role": "ATR Risk & BE",
                    "status": "paused",
                    "thought": "Ratio 1:1.65 en espera.",
                    "metric": "R:R 1:1.65",
                    "accent": "#eab308",
                },
            ],
            "operations": [],
            "radar": [],
        }
    finally:
        if conn is not None:
            conn.close()


class TradingHubHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _serve_static(self, req_path: str) -> None:
        if not DIST_DIR.exists():
            msg = b"dist/ not built yet. Run npm run build."
            self.send_response(503)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)
            return

        rel = req_path.lstrip("/") or "index.html"
        target = (DIST_DIR / rel).resolve()
        dist_root = DIST_DIR.resolve()
        if dist_root not in target.parents and target != dist_root:
            self.send_error(403, "Forbidden")
            return

        if not target.exists() or target.is_dir():
            target = dist_root / "index.html"

        data = target.read_bytes()
        mime, _ = mimetypes.guess_type(str(target))
        if not mime:
            mime = "application/octet-stream"
        if mime.startswith("text/") or mime == "application/javascript":
            mime = f"{mime}; charset=utf-8"

        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if target.name == "index.html":
            self.send_header("Cache-Control", "no-cache")
        else:
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/btc/state":
            self._send_json(200, _normalize_btc_state())
            return
        if path == "/api/synth/state":
            self._send_json(200, _normalize_synth_state())
            return
        if path == "/api/gold/state":
            self._send_json(200, _normalize_gold_state())
            return
        if path == "/api/health":
            self._send_json(200, {"status": "ok", "port": HUB_PORT})
            return

        self._serve_static(path)


def main() -> None:
    server = ThreadingHTTPServer((HUB_HOST, HUB_PORT), TradingHubHandler)
    print(f"Trading Hub 3D Gateway listening on http://{HUB_HOST}:{HUB_PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
