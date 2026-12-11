"""Read-only telemetry adapter for Deriv Boom & Crash (synth-hunter.service / synth_orders.db)."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import sqlite3
import time

from backend.adapters.base import (
    collect_systemd_health,
    iso_from_epoch,
    open_sqlite_ro,
    tail_journal_logs,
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


def _build_deriv_agents(
    setup_rows: list[sqlite3.Row],
    setup_counts: dict[str, int],
    settings: dict[str, str],
    queue: Mt5QueueSummary,
    open_trades: int,
    trading_paused: bool,
    now: float,
) -> list[dict]:
    """Build 4 specialized Deriv sub-agents directly from pending_setups & bot_settings."""
    mt5_auto = settings.get("mt5_auto", "1") == "1"

    def _pick_family(prefix: str) -> sqlite3.Row | None:
        family = [r for r in setup_rows if (r["symbol"] or "").upper().startswith(prefix)]
        for preferred in ("TRIGGERED", "PENDING"):
            for r in family:
                if (r["status"] or "").upper() == preferred:
                    return r
        return family[0] if family else None

    boom_row = _pick_family("BOOM")
    crash_row = _pick_family("CRASH")

    def _family_agent(agent_id: str, desk_id: int, display_name: str, row: sqlite3.Row | None) -> dict:
        if trading_paused:
            return {
                "agent_id": agent_id,
                "desk_id": desk_id,
                "display_name": display_name,
                "status": "OFFLINE",
                "dialogue": "Trading pausado por bot_settings (trading_paused=1).",
                "metric": "PAUSED",
                "badge_color": "red",
                "timestamp": now,
                "active_signal": False,
            }
        if row is None:
            return {
                "agent_id": agent_id,
                "desk_id": desk_id,
                "display_name": display_name,
                "status": "IDLE",
                "dialogue": f"Escaneando zonas de liquidez en {display_name}...",
                "metric": "Sin setups recientes",
                "badge_color": "yellow",
                "timestamp": float(now),
                "active_signal": False,
            }
        st = (row["status"] or "").upper()
        sym = row["symbol"] or ""
        otype = row["order_type"] or ""
        price = float(row["entry_price"] or 0.0)
        score = row["score"]
        zone = row["zone_source"] or "Zona"
        ticket = str(row["ticket"] or "").strip()
        is_active = st in {"PENDING", "TRIGGERED"}
        ticket_txt = f" · Ticket #{ticket}" if ticket else ""
        return {
            "agent_id": agent_id,
            "desk_id": desk_id,
            "display_name": display_name,
            "status": "EXECUTING" if is_active else "IDLE",
            "dialogue": f"{sym} {otype} @ {price:.2f} [{st}] · {zone} (Score {score}){ticket_txt}",
            "metric": f"{sym} {st} · Score {score}",
            "badge_color": "green" if is_active else "yellow",
            "timestamp": float(row["created_at"] or now),
            "active_signal": is_active,
        }

    pending_cnt = setup_counts.get("PENDING", 0)
    triggered_cnt = setup_counts.get("TRIGGERED", 0)
    latest = setup_rows[0] if setup_rows else None
    latest_desc = (
        f"{latest['symbol']} {latest['zone_source']} (Score {latest['score']})"
        if latest
        else "Sin zonas recientes"
    )
    sniper_active = (pending_cnt + triggered_cnt) > 0 and not trading_paused

    sniper_agent = {
        "agent_id": "sniper",
        "desk_id": 2,
        "display_name": "Zone Sniper",
        "status": "OFFLINE" if trading_paused else ("EXECUTING" if sniper_active else "IDLE"),
        "dialogue": (
            f"Zonas activas: {pending_cnt} LIMIT pendientes, {triggered_cnt} TRIGGERED. Última: {latest_desc}."
            if not trading_paused
            else "Escáner detenido (trading_paused=1)."
        ),
        "metric": f"Pending: {pending_cnt} · Open: {open_trades}",
        "badge_color": "red" if trading_paused else ("green" if sniper_active else "yellow"),
        "timestamp": float(latest["created_at"] if latest and latest["created_at"] else now),
        "active_signal": sniper_active,
    }

    last_order = queue.orders[0] if queue.orders else None
    last_order_txt = (
        f"{last_order.action} {last_order.symbol} [{last_order.status}]"
        if last_order
        else "Cola limpia"
    )
    dispatcher_active = (
        not trading_paused
        and mt5_auto
        and (queue.queued_count > 0 or queue.placed_limit_count > 0)
    )
    dispatcher_agent = {
        "agent_id": "dispatcher",
        "desk_id": 3,
        "display_name": "MT5 Dispatcher",
        "status": (
            "OFFLINE"
            if (trading_paused or not mt5_auto)
            else ("EXECUTING" if dispatcher_active else "IDLE")
        ),
        "dialogue": (
            f"MT5 Auto {'ON' if mt5_auto else 'OFF'} · Límite activas: {queue.placed_limit_count} · Sin procesar: {queue.queued_count}. Último: {last_order_txt}."
        ),
        "metric": f"Auto:{'ON' if mt5_auto else 'OFF'} | Q:{queue.queued_count} | L:{queue.placed_limit_count}",
        "badge_color": (
            "red"
            if (trading_paused or not mt5_auto)
            else ("yellow" if queue.recent_retcode_errors > 0 or queue.stale_queued_count > 0 else "green")
        ),
        "timestamp": float(queue.last_bridge_ts or now),
        "active_signal": dispatcher_active,
    }

    return [
        _family_agent("boom", 0, "Boom 500/1000", boom_row),
        _family_agent("crash", 1, "Crash 500/1000", crash_row),
        sniper_agent,
        dispatcher_agent,
    ]


def _read_deriv_db(db_path) -> tuple[BotMetrics, Mt5QueueSummary, list[dict], bool, str | None]:
    now = time.time()
    conn = open_sqlite_ro(db_path)
    try:
        settings_rows = conn.execute("SELECT key, value FROM bot_settings").fetchall()
        settings = {r["key"]: r["value"] for r in settings_rows}

        setup_counts_rows = conn.execute(
            "SELECT status, COUNT(*) AS c FROM pending_setups GROUP BY status"
        ).fetchall()
        setup_counts = {r["status"].upper(): int(r["c"]) for r in setup_counts_rows}

        setup_rows = conn.execute(
            "SELECT id, symbol, order_type, entry_price, sl_price, tp_price, status, score, zone_source, created_at, ticket, lots FROM pending_setups ORDER BY id DESC LIMIT 20"
        ).fetchall()
        latest_setup = setup_rows[0] if setup_rows else None

        queue_rows = conn.execute(
            """
            SELECT q.id, q.setup_id, q.action, q.symbol, q.order_type, q.entry_price,
                   q.sl_price, q.tp_price, q.status, q.ticket, q.created_at, q.lots,
                   ps.zone_source, ps.score, ps.status AS setup_status
            FROM mt5_queue q
            LEFT JOIN pending_setups ps ON ps.id = q.setup_id
            ORDER BY q.id DESC
            LIMIT 30
            """
        ).fetchall()
    finally:
        conn.close()

    mt5_tel: dict = {}
    if settings.get("mt5_telemetry_json"):
        try:
            mt5_tel = json.loads(settings["mt5_telemetry_json"])
        except json.JSONDecodeError:
            mt5_tel = {}

    trading_paused = settings.get("trading_paused", "0") == "1"

    realized_pnl = float(mt5_tel.get("realized_pnl_usd") or 0.0)
    floating_pnl = float(mt5_tel.get("floating_pnl_usd") or 0.0)
    net_pnl = float(mt5_tel.get("net_pnl_usd") or (realized_pnl + floating_pnl))
    closed_trades = int(mt5_tel.get("closed_trades") or (setup_counts.get("WON", 0) + setup_counts.get("LOST", 0) + setup_counts.get("CLOSED", 0)))
    open_trades = int(mt5_tel.get("open_positions") or setup_counts.get("TRIGGERED", 0))

    if "win_rate_pct" in mt5_tel:
        win_rate = float(mt5_tel.get("win_rate_pct") or 0.0)
    else:
        won = setup_counts.get("WON", 0)
        lost = setup_counts.get("LOST", 0)
        win_rate = round((won / (won + lost)) * 100.0, 2) if (won + lost) > 0 else 0.0

    orders: list[Mt5QueueOrder] = []
    recent_errors: list[str] = []
    queued_unprocessed = 0
    stale_queued = 0
    recent_retcode_errors = 0
    last_created_ep: float | None = None

    for r in queue_rows:
        raw_action = (r["action"] or "").upper()
        order_type = (r["order_type"] or "").upper()
        status = (r["status"] or "").upper()
        ticket = str(r["ticket"] or "").strip()
        has_ticket = bool(ticket and ticket != "0")
        c_at = float(r["created_at"]) if r["created_at"] else None
        if c_at and (last_created_ep is None or c_at > last_created_ep):
            last_created_ep = c_at

        # Normalize PLACE -> PLACE_LIMIT when order_type is a LIMIT order so unified UI filter catches all bots
        norm_action = "PLACE_LIMIT" if (raw_action == "PLACE" and "LIMIT" in order_type) else raw_action

        # Separate orders already sent/placed with a ticket waiting for price from genuinely unprocessed queued commands
        is_sent_or_placed = status in {"SENT", "PLACED"} or (status in {"QUEUED", "PENDING"} and has_ticket)
        is_unprocessed_queue = status in {"QUEUED", "PENDING"} and not has_ticket

        if is_unprocessed_queue:
            queued_unprocessed += 1
            if c_at is not None and (now - c_at) > STALE_QUEUE_THRESHOLD_SEC:
                stale_queued += 1

        if status.startswith("ERROR") and status not in {"ERROR_PENDING_NOT_FILLED", "ERROR_NOT_IMPROVED"}:
            recent_errors.append(f"#{r['id']} {r['symbol']} {raw_action}: {status}")
            if c_at is not None and (now - c_at) <= RECENT_ERROR_WINDOW_SEC:
                recent_retcode_errors += 1

        side = "BUY" if "BUY" in order_type else ("SELL" if "SELL" in order_type else "")
        note_parts = []
        if is_sent_or_placed and has_ticket:
            note_parts.append(f"ticket={ticket}")
        if r["zone_source"]:
            note_parts.append(str(r["zone_source"]))
        if r["score"] is not None:
            note_parts.append(f"Score {r['score']}")
        if r["setup_status"]:
            note_parts.append(f"setup={r['setup_status']}")

        orders.append(
            Mt5QueueOrder(
                id=r["id"],
                bot="deriv",
                action=norm_action,
                symbol=r["symbol"] or "",
                side=side,
                order_type=order_type or raw_action,
                lots=float(r["lots"] or 0.0),
                entry_price=float(r["entry_price"] or 0.0),
                sl_price=float(r["sl_price"] or 0.0),
                tp_price=float(r["tp_price"] or 0.0),
                status=status,
                ticket=ticket,
                retcode=0,
                latency_ms=None,
                created_at=iso_from_epoch(c_at),
                note=" | ".join(note_parts) if note_parts else None,
            )
        )

    # Active limit setups waiting for price execution in MT5 (not unprocessed queue commands)
    placed_limit_count = setup_counts.get("PENDING", 0)
    last_sig = iso_from_epoch(latest_setup["created_at"]) if latest_setup else iso_from_epoch(last_created_ep)

    # Approximate drawdown from negative net_pnl relative to 1000 baseline if underwater
    drawdown_pct = round(max(0.0, (-net_pnl / 1000.0) * 100.0), 2) if net_pnl < 0 else 0.0

    # Check DB WAL mtime as heartbeat proxy for active MT5 EA telemetry writes
    wal_path = db_path.parent / f"{db_path.name}-wal"
    hb_ts = None
    for p in (wal_path, db_path):
        if p.exists():
            hb_ts = max(hb_ts or 0.0, p.stat().st_mtime)

    bridge_connected = bool(hb_ts and (now - hb_ts) < 90.0 and settings.get("mt5_auto", "1") == "1")

    metrics = BotMetrics(
        net_pnl_usd=round(net_pnl, 2),
        daily_pnl_usd=round(floating_pnl, 2),  # MT5 telemetry snapshot does not separate daily realized vs total realized
        realized_pnl_usd=round(realized_pnl, 2),
        floating_pnl_usd=round(floating_pnl, 2),
        win_rate_pct=round(win_rate, 2),
        drawdown_pct=drawdown_pct,
        total_trades=closed_trades,
        open_trades=open_trades,
        pending_orders=placed_limit_count + queued_unprocessed,
        balance_usd=0.0,
        equity_usd=0.0,
        last_signal_at=last_sig,
        last_heartbeat_ts=hb_ts,
    )

    queue = Mt5QueueSummary(
        pending_count=queued_unprocessed,
        pending_queue_count=queued_unprocessed,
        place_limit_count=placed_limit_count,
        queued_count=queued_unprocessed,
        stale_queued_count=stale_queued,
        placed_limit_count=placed_limit_count,
        recent_retcode_errors=recent_retcode_errors,
        avg_latency_ms=None,
        error_count=len(recent_errors),
        recent_errors=recent_errors[:10],
        bridge_connected=bridge_connected,
        last_bridge_ts=hb_ts,
        orders=orders,
    )

    agents = _build_deriv_agents(
        setup_rows=setup_rows,
        setup_counts=setup_counts,
        settings=settings,
        queue=queue,
        open_trades=open_trades,
        trading_paused=trading_paused,
        now=now,
    )

    return metrics, queue, agents, trading_paused, None


async def collect_deriv_snapshot() -> BotSnapshot:
    cfg = BOT_CONFIGS["deriv"]
    now = time.time()
    health_task = asyncio.create_task(collect_systemd_health(cfg.service_name, cfg.killswitch_flag))
    logs_task = asyncio.create_task(tail_journal_logs(cfg.service_name, "deriv", 50))

    metrics = BotMetrics()
    queue = Mt5QueueSummary()
    agents: list[dict] = []
    trading_paused = False
    degraded_reason: str | None = None

    try:
        metrics, queue, agents, trading_paused, degraded_reason = await asyncio.to_thread(_read_deriv_db, cfg.db_path)
    except sqlite3.OperationalError as exc:
        degraded_reason = f"SQLite RO degraded: {exc}"
    except Exception as exc:
        degraded_reason = f"Deriv collector error: {exc}"

    health = await health_task
    logs = await logs_task

    if trading_paused:
        health.killswitch_active = True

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
        id="deriv",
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
