"""Read-only telemetry adapter for BTC Futures (btc-trading.service / trading_bot.db)."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
import time

from backend.adapters.base import (
    collect_systemd_health,
    compute_max_drawdown_pct,
    iso_from_epoch,
    open_sqlite_ro,
    tail_file_logs,
)
from backend.config import BOT_CONFIGS
from backend.models import (
    BotMetrics,
    BotSnapshot,
    LogEntry,
    Mt5QueueOrder,
    Mt5QueueSummary,
)


RECENT_ERROR_WINDOW_SEC = 300.0
STALE_QUEUE_THRESHOLD_SEC = 10.0


def _read_btc_db(db_path) -> tuple[BotMetrics, Mt5QueueSummary, list[dict], str | None]:
    now = time.time()
    conn = open_sqlite_ro(db_path)
    try:
        bal_row = conn.execute(
            "SELECT initial_balance, current_balance FROM account_balance ORDER BY id DESC LIMIT 1"
        ).fetchone()
        state_row = conn.execute("SELECT balance FROM account_state WHERE id = 1").fetchone()

        settings_rows = conn.execute("SELECT key, value FROM runtime_settings").fetchall()
        settings = {r["key"]: r["value"] for r in settings_rows}

        active_pos = conn.execute(
            "SELECT id, side, entry_price, stop_loss, take_profit, size_btc, opened_at, active_playbook FROM active_position"
        ).fetchall()
        armed_rows = conn.execute(
            "SELECT id, side, target_entry_price, stop_loss, take_profit, size_btc, status, created_at FROM armed_orders"
        ).fetchall()

        today_prefix = dt.datetime.now(tz=dt.timezone.utc).strftime("%Y-%m-%d")
        agg = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN COALESCE(net_pnl, pnl_usd, 0) > 0 THEN 1 ELSE 0 END) AS wins,
                COALESCE(SUM(COALESCE(net_pnl, pnl_usd, 0)), 0.0) AS total_pnl,
                COALESCE(SUM(CASE WHEN substr(closed_at, 1, 10) = ? THEN COALESCE(net_pnl, pnl_usd, 0) ELSE 0.0 END), 0.0) AS daily_pnl,
                MAX(closed_at) AS last_closed
            FROM closed_trades
            """,
            (today_prefix,),
        ).fetchone()

        pnl_rows = conn.execute(
            "SELECT COALESCE(net_pnl, pnl_usd, 0.0) AS pnl FROM closed_trades ORDER BY id ASC LIMIT 5000"
        ).fetchall()

        queue_rows = conn.execute(
            """
            SELECT id, action, side, lots, limit_price, sl_price, tp_price, status,
                   ticket, retcode, created_at, updated_at
            FROM mt5_queue
            ORDER BY id DESC
            LIMIT 30
            """
        ).fetchall()

        agent_rows = conn.execute(
            """
            SELECT agent_id, desk_id, display_name, status, dialogue, metric, badge_color, timestamp
            FROM telemetry_state
            ORDER BY desk_id ASC
            """
        ).fetchall()
    finally:
        conn.close()

    initial_bal = float(bal_row["initial_balance"]) if bal_row and bal_row["initial_balance"] else 1000.0
    paper_bal = float(
        (bal_row["current_balance"] if bal_row else None)
        or (state_row["balance"] if state_row else None)
        or initial_bal
    )

    mt5_tel: dict = {}
    if settings.get("mt5_telemetry_json"):
        try:
            mt5_tel = json.loads(settings["mt5_telemetry_json"])
        except json.JSONDecodeError:
            mt5_tel = {}

    mt5_ts = float(mt5_tel["ts"]) if mt5_tel.get("ts") else None
    floating_pnl = float(mt5_tel.get("pos_profit") or 0.0)
    mt5_balance = float(mt5_tel.get("balance") or 0.0)
    mt5_equity = float(mt5_tel.get("equity") or 0.0)
    has_mt5_pos = bool(mt5_tel.get("has_position"))
    has_mt5_pend = bool(mt5_tel.get("has_pending"))

    total_trades = int(agg["total"] or 0)
    wins = int(agg["wins"] or 0)
    realized_pnl = float(agg["total_pnl"] or 0.0)
    daily_pnl = float(agg["daily_pnl"] or 0.0)
    win_rate = round((wins / total_trades) * 100.0, 2) if total_trades > 0 else 0.0
    drawdown_pct = compute_max_drawdown_pct([float(r["pnl"] or 0.0) for r in pnl_rows], initial_capital=initial_bal)

    open_trades = len(active_pos) + (1 if has_mt5_pos and len(active_pos) == 0 else 0)

    orders: list[Mt5QueueOrder] = []
    latencies: list[float] = []
    recent_errors: list[str] = []
    queued_unprocessed = 0
    stale_queued = 0
    placed_from_queue = 0
    recent_retcode_errors = 0

    for r in queue_rows:
        action = (r["action"] or "").upper()
        status = (r["status"] or "").upper()
        ticket = str(r["ticket"] or "").strip()
        has_ticket = bool(ticket and ticket != "0")
        c_at = float(r["created_at"]) if r["created_at"] else None
        u_at = float(r["updated_at"]) if r["updated_at"] else None
        err_ts = u_at or c_at
        latency_ms: float | None = None
        if c_at and u_at and u_at >= c_at and status == "OK" and action != "CANCEL_LIMIT":
            diff_ms = round((u_at - c_at) * 1000.0, 1)
            if diff_ms <= 60_000.0:
                latency_ms = diff_ms
                latencies.append(latency_ms)

        # Separate orders with ticket / SENT / PLACED waiting for execution vs unprocessed queued commands
        is_sent_or_placed = status in {"SENT", "PLACED"} or (status in {"QUEUED", "PENDING"} and has_ticket)
        is_unprocessed_queue = status in {"QUEUED", "PENDING"} and not has_ticket

        if is_unprocessed_queue:
            queued_unprocessed += 1
            if c_at is not None and (now - c_at) > STALE_QUEUE_THRESHOLD_SEC:
                stale_queued += 1
        elif is_sent_or_placed and "LIMIT" in action:
            placed_from_queue += 1

        if "ERROR" in status or (r["retcode"] not in (None, 0, 10008, 10009)):
            recent_errors.append(f"#{r['id']} {action} {status} (ret={r['retcode']})")
            if err_ts is not None and (now - err_ts) <= RECENT_ERROR_WINDOW_SEC:
                recent_retcode_errors += 1

        orders.append(
            Mt5QueueOrder(
                id=r["id"],
                bot="btc",
                action=action,
                symbol=mt5_tel.get("symbol") or "BTCUSD",
                side=r["side"] or "",
                order_type="LIMIT" if "LIMIT" in action else action,
                lots=float(r["lots"] or 0.0),
                entry_price=float(r["limit_price"] or 0.0),
                sl_price=float(r["sl_price"] or 0.0),
                tp_price=float(r["tp_price"] or 0.0),
                status=status,
                ticket=ticket,
                retcode=int(r["retcode"] or 0),
                latency_ms=latency_ms,
                created_at=iso_from_epoch(c_at),
                note=f"mode={settings.get('execution_mode', 'UNKNOWN')}",
            )
        )

    # Active limit orders waiting for price execution in MT5 (not unprocessed queue commands)
    live_mt5_pending = 1 if (has_mt5_pend and mt5_tel.get("pend_ticket")) else 0
    placed_limit_count = max(live_mt5_pending, placed_from_queue) + len(armed_rows)

    bridge_connected = bool(mt5_ts and (now - mt5_ts) < 120.0)
    # Surface real response time of the most recent processed command (queue_rows is ordered DESC)
    avg_latency = latencies[0] if latencies else None

    agents = [
        {
            "agent_id": a["agent_id"],
            "desk_id": a["desk_id"],
            "display_name": a["display_name"],
            "status": a["status"],
            "dialogue": a["dialogue"],
            "metric": a["metric"],
            "badge_color": a["badge_color"],
            "timestamp": a["timestamp"],
            "active_signal": (a["status"] or "").upper() in {"EXECUTING", "ACTIVE", "SIGNAL"},
        }
        for a in agent_rows
    ]

    metrics = BotMetrics(
        net_pnl_usd=round(realized_pnl + floating_pnl, 2),
        daily_pnl_usd=round(daily_pnl + floating_pnl, 2),
        realized_pnl_usd=round(realized_pnl, 2),
        floating_pnl_usd=round(floating_pnl, 2),
        win_rate_pct=win_rate,
        drawdown_pct=drawdown_pct,
        total_trades=total_trades,
        open_trades=open_trades,
        pending_orders=placed_limit_count + queued_unprocessed,
        balance_usd=round(mt5_balance or paper_bal, 2),
        equity_usd=round(mt5_equity or (paper_bal + floating_pnl), 2),
        last_signal_at=iso_from_epoch(mt5_ts) or (agg["last_closed"] or None),
        last_heartbeat_ts=mt5_ts,
    )

    queue = Mt5QueueSummary(
        pending_count=queued_unprocessed,
        pending_queue_count=queued_unprocessed,
        place_limit_count=placed_limit_count,
        queued_count=queued_unprocessed,
        stale_queued_count=stale_queued,
        placed_limit_count=placed_limit_count,
        recent_retcode_errors=recent_retcode_errors,
        avg_latency_ms=avg_latency,
        error_count=len(recent_errors),
        recent_errors=recent_errors[:10],
        bridge_connected=bridge_connected,
        last_bridge_ts=mt5_ts,
        orders=orders,
    )

    return metrics, queue, agents, None


async def collect_btc_snapshot() -> BotSnapshot:
    cfg = BOT_CONFIGS["btc"]
    now = time.time()
    health_task = asyncio.create_task(collect_systemd_health(cfg.service_name, cfg.killswitch_flag))
    logs_task = asyncio.to_thread(tail_file_logs, cfg.log_path, "btc", 50)

    metrics = BotMetrics()
    queue = Mt5QueueSummary()
    agents: list[dict] = []
    degraded_reason: str | None = None

    try:
        metrics, queue, agents, degraded_reason = await asyncio.to_thread(_read_btc_db, cfg.db_path)
    except sqlite3.OperationalError as exc:
        degraded_reason = f"SQLite RO degraded: {exc}"
    except Exception as exc:
        degraded_reason = f"BTC collector error: {exc}"

    health = await health_task
    logs = await logs_task

    if health.active_state != "active" or health.killswitch_active:
        node_state = "down"
        for ag in agents:
            ag["status"] = "OFFLINE"
            ag["badge_color"] = "red"
            ag["active_signal"] = False
    elif degraded_reason or queue.recent_retcode_errors > 0 or queue.stale_queued_count > 0:
        node_state = "degraded"
        if not degraded_reason:
            reasons: list[str] = []
            if queue.recent_retcode_errors > 0:
                reasons.append(f"{queue.recent_retcode_errors} errores retcode recientes")
            if queue.stale_queued_count > 0:
                reasons.append(f"{queue.stale_queued_count} comandos MT5 sin procesar (>10s)")
            degraded_reason = " | ".join(reasons)
    else:
        node_state = "healthy"

    return BotSnapshot(
        id="btc",
        name=cfg.display_name,
        symbol_group=cfg.symbol_group,
        node_state=node_state,
        degraded_reason=degraded_reason,
        status=health,
        metrics=metrics,
        mt5_queue=queue,
        logs=logs,
        agents=agents,
        updated_at=now,
    )
