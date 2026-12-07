"""Unified telemetry and control Pydantic models."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ServiceHealth(BaseModel):
    service_name: str
    active_state: str = "unknown"
    sub_state: str = "unknown"
    pid: int | None = None
    cpu_percent: float = 0.0
    ram_mb: float = 0.0
    uptime_seconds: int = 0
    killswitch_active: bool = False


class BotMetrics(BaseModel):
    net_pnl_usd: float = 0.0
    daily_pnl_usd: float = 0.0
    realized_pnl_usd: float = 0.0
    floating_pnl_usd: float = 0.0
    win_rate_pct: float = 0.0
    drawdown_pct: float = 0.0
    total_trades: int = 0
    open_trades: int = 0
    pending_orders: int = 0
    balance_usd: float = 0.0
    equity_usd: float = 0.0
    last_signal_at: str | None = None
    last_heartbeat_ts: float | None = None


class Mt5QueueOrder(BaseModel):
    id: int | str
    bot: Literal["oro", "btc", "deriv"]
    action: str
    symbol: str
    side: str
    order_type: str
    lots: float = 0.0
    entry_price: float = 0.0
    sl_price: float = 0.0
    tp_price: float = 0.0
    status: str
    ticket: str = ""
    retcode: int = 0
    latency_ms: float | None = None
    created_at: str = ""
    note: str | None = None


class Mt5QueueSummary(BaseModel):
    pending_count: int = 0
    pending_queue_count: int = 0
    place_limit_count: int = 0
    queued_count: int = 0
    stale_queued_count: int = 0
    placed_limit_count: int = 0
    recent_retcode_errors: int = 0
    avg_latency_ms: float | None = None
    error_count: int = 0
    recent_errors: list[str] = Field(default_factory=list)
    bridge_connected: bool = False
    last_bridge_ts: float | None = None
    orders: list[Mt5QueueOrder] = Field(default_factory=list)


class LogEntry(BaseModel):
    bot: Literal["oro", "btc", "deriv"]
    level: Literal["ERROR", "WARN", "INFO"] = "INFO"
    timestamp: str = ""
    message: str
    source: str = ""


class BotSnapshot(BaseModel):
    id: Literal["oro", "btc", "deriv"]
    name: str
    symbol_group: str
    node_state: Literal["healthy", "degraded", "down"] = "down"
    degraded_reason: str | None = None
    status: ServiceHealth
    metrics: BotMetrics
    mt5_queue: Mt5QueueSummary
    logs: list[LogEntry] = Field(default_factory=list)
    agents: list[dict] = Field(default_factory=list)
    updated_at: float


class ConsolidatedMetrics(BaseModel):
    net_pnl_usd: float = 0.0
    daily_pnl_usd: float = 0.0
    floating_pnl_usd: float = 0.0
    open_trades: int = 0
    pending_mt5_orders: int = 0
    active_bots: int = 0
    total_bots: int = 3
    avg_latency_ms: float | None = None
    bridge_status: Literal["online", "degraded", "offline"] = "offline"


class HubSnapshot(BaseModel):
    timestamp: float
    consolidated: ConsolidatedMetrics
    bots: dict[str, BotSnapshot]
    all_orders: list[Mt5QueueOrder] = Field(default_factory=list)
    all_logs: list[LogEntry] = Field(default_factory=list)
    orchestrator: dict[str, Any] | None = None


class ControlResponse(BaseModel):
    ok: bool
    bot: str
    action: str
    service: str
    killswitch_active: bool
    message: str
    active_state: str = "unknown"
