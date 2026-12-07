"""Read-only telemetry adapter for Oro XAUUSD (gold-bot.service / gold_trades.db)."""

from __future__ import annotations

import asyncio
import datetime as dt
import sqlite3
import time

from backend.adapters.base import (
    collect_systemd_health,
    compute_max_drawdown_pct,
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

_OPEN_STATUSES = {"OPEN", "ACTIVE", "TRIGGERED", "FILLED", "RUNNING"}
_PENDING_STATUSES = {"SIGNAL_SENT", "PENDING", "PLACED", "QUEUED", "ARMED"}
_CLOSED_STATUSES = {"CLOSED", "WON", "LOST", "TP_HIT", "SL_HIT", "BE_CLOSED"}


def _parse_iso_ts(raw: str | None) -> float | None:
    if not raw:
        return None
    try:
        return dt.datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _read_oro_db(db_path) -> tuple[BotMetrics, Mt5QueueSummary, list[LogEntry], str | None]:
    conn = open_sqlite_ro(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, trade_uid, symbol, order_type, direction, execution_mode, status,
                   entry_price, sl_price, tp_price, lot_size, risk_usd, reason, cancel_reason,
                   created_at, placed_at, activated_at, closed_at, pnl_usd, r_multiple, updated_at
            FROM trades
            ORDER BY id ASC
            """
        ).fetchall()

        events = conn.execute(
            """
            SELECT te.id, te.trade_id, te.from_status, te.to_status, te.note, te.created_at, t.trade_uid
            FROM trade_events te
            LEFT JOIN trades t ON t.id = te.trade_id
            ORDER BY te.id DESC
            LIMIT 25
            """
        ).fetchall()
    finally:
        conn.close()

    today_prefix = dt.datetime.now(tz=dt.timezone.utc).strftime("%Y-%m-%d")
    realized_pnl = 0.0
    daily_pnl = 0.0
    wins = 0
    closed_count = 0
    open_trades = 0
    pending_orders = 0
    pnl_series: list[float] = []
    last_signal_at: str | None = None

    latencies: list[float] = []
    recent_errors: list[str] = []
    orders: list[Mt5QueueOrder] = []

    for r in rows:
        status = (r["status"] or "").upper()
        pnl = float(r["pnl_usd"]) if r["pnl_usd"] is not None else None
        created_at = r["created_at"] or ""
        if created_at:
            last_signal_at = created_at

        if status in _OPEN_STATUSES:
            open_trades += 1
        elif status in _PENDING_STATUSES:
            pending_orders += 1

        if status in _CLOSED_STATUSES or (r["closed_at"] and pnl is not None):
            closed_count += 1
            val = pnl or 0.0
            realized_pnl += val
            pnl_series.append(val)
            if val > 0:
                wins += 1
            if (r["closed_at"] or "").startswith(today_prefix):
                daily_pnl += val

        if r["cancel_reason"]:
            recent_errors.append(f"{r['trade_uid']}: {r['cancel_reason']}")

        created_ep = _parse_iso_ts(r["created_at"])
        placed_ep = _parse_iso_ts(r["placed_at"])
        latency_ms: float | None = None
        if created_ep and placed_ep and placed_ep >= created_ep:
            latency_ms = round((placed_ep - created_ep) * 1000.0, 1)
            latencies.append(latency_ms)

        # Normalize LIMIT signal flow for unified queue view (most recent 20)
        orders.append(
            Mt5QueueOrder(
                id=r["id"],
                bot="oro",
                action="PLACE_LIMIT" if (r["execution_mode"] or "").upper() == "LIMIT" else (r["order_type"] or "SIGNAL"),
                symbol=r["symbol"] or "XAUUSD",
                side=r["direction"] or "",
                order_type=r["order_type"] or "LIMIT",
                lots=float(r["lot_size"] or 0.0),
                entry_price=float(r["entry_price"] or 0.0),
                sl_price=float(r["sl_price"] or 0.0),
                tp_price=float(r["tp_price"] or 0.0),
                status=status,
                ticket=r["trade_uid"] or "",
                retcode=0,
                latency_ms=latency_ms,
                created_at=created_at,
                note=r["cancel_reason"] or r["reason"],
            )
        )

    orders = list(reversed(orders[-20:]))
    win_rate = round((wins / closed_count) * 100.0, 2) if closed_count > 0 else 0.0
    drawdown_pct = compute_max_drawdown_pct(pnl_series, initial_capital=1000.0)
    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else None

    db_logs = [
        LogEntry(
            bot="oro",
            level="WARN" if ev["to_status"] in {"EXPIRED", "CANCELLED", "ERROR"} else "INFO",
            timestamp=ev["created_at"] or "",
            message=f"[{ev['trade_uid'] or ev['trade_id']}] {ev['from_status'] or 'NEW'} -> {ev['to_status']}: {ev['note'] or ''}",
            source="gold_trades.db",
        )
        for ev in events
    ]

    metrics = BotMetrics(
        net_pnl_usd=round(realized_pnl, 2),
        daily_pnl_usd=round(daily_pnl, 2),
        realized_pnl_usd=round(realized_pnl, 2),
        floating_pnl_usd=0.0,
        win_rate_pct=win_rate,
        drawdown_pct=drawdown_pct,
        total_trades=len(rows),
        open_trades=open_trades,
        pending_orders=pending_orders,
        balance_usd=0.0,
        equity_usd=0.0,
        last_signal_at=last_signal_at,
        last_heartbeat_ts=_parse_iso_ts(last_signal_at),
    )

    place_limit_cnt = sum(1 for o in orders if o.action == "PLACE_LIMIT" and o.status in _PENDING_STATUSES)
    queue = Mt5QueueSummary(
        pending_count=pending_orders,
        pending_queue_count=0,
        place_limit_count=place_limit_cnt,
        queued_count=0,
        stale_queued_count=0,
        placed_limit_count=place_limit_cnt,
        recent_retcode_errors=0,
        avg_latency_ms=avg_latency,
        error_count=len(recent_errors),
        recent_errors=recent_errors[-10:],
        bridge_connected=False,  # Oro sends signals via Telegram, not MT5 EA polling
        last_bridge_ts=None,
        orders=orders,
    )

    return metrics, queue, db_logs, None


def _build_oro_agents(
    metrics: BotMetrics,
    orders: list[Mt5QueueOrder],
    file_logs: list[LogEntry],
    now: float,
) -> list[dict]:
    """Synthesize ORO's 3 low-poly agents from gold_trades.db & gold_bot.log."""
    macro_log = next(
        (lg for lg in file_logs if "macro" in lg.message.lower() or "veto" in lg.message.lower()),
        None,
    )
    latest_order = orders[0] if orders else None

    if macro_log:
        raw_msg = macro_log.message.split("|")[-1].strip()
        macro_ts = _parse_iso_ts(macro_log.timestamp)
        is_recent_macro = macro_ts is None or (now - macro_ts) <= 300.0
        macro_active = ("veto" in raw_msg.lower()) and is_recent_macro
        macro_dialogue = raw_msg[:180]
        macro_metric = "VETO MACRO ACTIVO" if macro_active else "Calendario Macro OK"
        macro_status = "EXECUTING" if macro_active else "IDLE"
        macro_color = "yellow" if macro_active else "green"
    else:
        macro_dialogue = "Monitoreando calendario macroeconómico USD / Fed / CPI."
        macro_metric = "Sin vetos macro"
        macro_status = "IDLE"
        macro_color = "green"

    has_active_signal = metrics.open_trades > 0 or metrics.pending_orders > 0
    if latest_order:
        quant_dialogue = (
            f"Última señal {latest_order.symbol} {latest_order.order_type} @ "
            f"{latest_order.entry_price:.2f} [{latest_order.status}]"
            + (f" — {latest_order.note[:95]}" if latest_order.note else "")
        )
        quant_metric = f"{latest_order.symbol} {latest_order.side} · {latest_order.status}"
    else:
        quant_dialogue = "Escaneando estructura EMA50/200 1H y retrocesos EMA20 15m en XAUUSD."
        quant_metric = f"Total señales: {metrics.total_trades}"

    quant_status = "EXECUTING" if has_active_signal else "IDLE"

    risk_status = "EXECUTING" if metrics.open_trades > 0 else "IDLE"
    risk_dialogue = (
        f"PnL Realizado: ${metrics.realized_pnl_usd:.2f} · Max DD: {metrics.drawdown_pct:.1f}% · "
        f"Abiertas: {metrics.open_trades} · Pendientes: {metrics.pending_orders}"
    )
    risk_metric = f"WR {metrics.win_rate_pct:.1f}% | DD {metrics.drawdown_pct:.1f}%"

    return [
        {
            "agent_id": "macro",
            "desk_id": 0,
            "display_name": "Macro Analyst",
            "status": macro_status,
            "dialogue": macro_dialogue,
            "metric": macro_metric,
            "badge_color": macro_color,
            "timestamp": now,
            "active_signal": macro_status == "EXECUTING",
        },
        {
            "agent_id": "quant",
            "desk_id": 1,
            "display_name": "Gold Quant",
            "status": quant_status,
            "dialogue": quant_dialogue,
            "metric": quant_metric,
            "badge_color": "green" if has_active_signal else "yellow",
            "timestamp": now,
            "active_signal": has_active_signal,
        },
        {
            "agent_id": "risk_guard",
            "desk_id": 2,
            "display_name": "Risk Guard",
            "status": risk_status,
            "dialogue": risk_dialogue,
            "metric": risk_metric,
            "badge_color": "green" if metrics.drawdown_pct < 5.0 else "yellow",
            "timestamp": now,
            "active_signal": metrics.open_trades > 0,
        },
    ]


async def collect_oro_snapshot() -> BotSnapshot:
    cfg = BOT_CONFIGS["oro"]
    now = time.time()
    health_task = asyncio.create_task(collect_systemd_health(cfg.service_name, cfg.killswitch_flag))
    file_logs_task = asyncio.to_thread(tail_file_logs, cfg.log_path, "oro", 40)

    metrics = BotMetrics()
    queue = Mt5QueueSummary()
    db_logs: list[LogEntry] = []
    degraded_reason: str | None = None

    try:
        metrics, queue, db_logs, degraded_reason = await asyncio.to_thread(_read_oro_db, cfg.db_path)
    except sqlite3.OperationalError as exc:
        degraded_reason = f"SQLite RO degraded: {exc}"
    except Exception as exc:
        degraded_reason = f"Oro collector error: {exc}"

    health = await health_task
    file_logs = await file_logs_task
    combined_logs = (file_logs + db_logs)[:50]
    if file_logs and not metrics.last_heartbeat_ts:
        metrics.last_heartbeat_ts = now

    agents = _build_oro_agents(metrics, queue.orders, file_logs, now)

    if health.active_state != "active" or health.killswitch_active:
        node_state = "down"
        for ag in agents:
            ag["status"] = "OFFLINE"
            ag["badge_color"] = "red"
            ag["active_signal"] = False
    elif degraded_reason or queue.pending_count >= 5 or any(lg.level == "ERROR" for lg in file_logs[:3]):
        node_state = "degraded"
    else:
        node_state = "healthy"

    return BotSnapshot(
        id="oro",
        name=cfg.display_name,
        symbol_group=cfg.symbol_group,
        node_state=node_state,
        degraded_reason=degraded_reason,
        status=health,
        metrics=metrics,
        mt5_queue=queue,
        logs=combined_logs,
        agents=agents,
        updated_at=now,
    )
