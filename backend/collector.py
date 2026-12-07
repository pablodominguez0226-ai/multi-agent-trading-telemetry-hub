"""Unified telemetry collector aggregating all 3 bot adapters."""

from __future__ import annotations

import asyncio
import time

from backend.adapters import collect_btc_snapshot, collect_deriv_snapshot, collect_oro_snapshot
from backend.models import (
    BotSnapshot,
    ConsolidatedMetrics,
    HubSnapshot,
    LogEntry,
    Mt5QueueOrder,
)
from backend.orchestrator.routes import get_orchestrator_store


async def collect_hub_snapshot() -> HubSnapshot:
    """Gather all 3 bot snapshots concurrently without cross-failure."""
    oro_snap, btc_snap, deriv_snap = await asyncio.gather(
        collect_oro_snapshot(),
        collect_btc_snapshot(),
        collect_deriv_snapshot(),
    )

    bots: dict[str, BotSnapshot] = {
        "oro": oro_snap,
        "btc": btc_snap,
        "deriv": deriv_snap,
    }

    net_pnl = round(sum(b.metrics.net_pnl_usd for b in bots.values()), 2)
    daily_pnl = round(sum(b.metrics.daily_pnl_usd for b in bots.values()), 2)
    floating_pnl = round(sum(b.metrics.floating_pnl_usd for b in bots.values()), 2)
    open_trades = sum(b.metrics.open_trades for b in bots.values())
    pending_mt5 = sum(b.mt5_queue.pending_queue_count for b in bots.values())
    active_bots = sum(1 for b in bots.values() if b.status.active_state == "active" and not b.status.killswitch_active)

    latencies = [b.mt5_queue.avg_latency_ms for b in bots.values() if b.mt5_queue.avg_latency_ms is not None]
    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else None

    bridge_connected_count = sum(1 for b in bots.values() if b.mt5_queue.bridge_connected)
    total_recent_errors = sum(b.mt5_queue.recent_retcode_errors for b in bots.values())
    total_stale_queued = sum(b.mt5_queue.stale_queued_count for b in bots.values())

    if bridge_connected_count == 0 and active_bots == 0:
        bridge_status = "offline"
    elif total_recent_errors > 0 or total_stale_queued > 0:
        bridge_status = "degraded"
    elif bridge_connected_count > 0 or active_bots > 0:
        bridge_status = "online"
    else:
        bridge_status = "offline"

    all_orders: list[Mt5QueueOrder] = []
    all_logs: list[LogEntry] = []
    for b in bots.values():
        all_orders.extend(b.mt5_queue.orders)
        all_logs.extend(b.logs)

    all_orders.sort(key=lambda o: str(o.created_at), reverse=True)
    all_logs.sort(key=lambda l: str(l.timestamp), reverse=True)

    orchestrator_payload = await asyncio.to_thread(get_orchestrator_store().get_health_payload)

    return HubSnapshot(
        timestamp=time.time(),
        consolidated=ConsolidatedMetrics(
            net_pnl_usd=net_pnl,
            daily_pnl_usd=daily_pnl,
            floating_pnl_usd=floating_pnl,
            open_trades=open_trades,
            pending_mt5_orders=pending_mt5,
            active_bots=active_bots,
            total_bots=len(bots),
            avg_latency_ms=avg_latency,
            bridge_status=bridge_status,
        ),
        bots=bots,
        all_orders=all_orders[:60],
        all_logs=all_logs[:100],
        orchestrator=orchestrator_payload,
    )
