export type BotId = 'oro' | 'btc' | 'deriv';
export type NodeState = 'healthy' | 'degraded' | 'down';
export type ControlAction = 'start' | 'stop' | 'restart' | 'killswitch';

export interface ServiceHealth {
  service_name: string;
  active_state: string;
  sub_state: string;
  pid: number | null;
  cpu_percent: number;
  ram_mb: number;
  uptime_seconds: number;
  killswitch_active: boolean;
}

export interface BotMetrics {
  net_pnl_usd: number;
  daily_pnl_usd: number;
  realized_pnl_usd: number;
  floating_pnl_usd: number;
  win_rate_pct: number;
  drawdown_pct: number;
  total_trades: number;
  open_trades: number;
  pending_orders: number;
  balance_usd: number;
  equity_usd: number;
  last_signal_at: string | null;
  last_heartbeat_ts: number | null;
}

export interface Mt5QueueOrder {
  id: number | string;
  bot: BotId;
  action: string;
  symbol: string;
  side: string;
  order_type: string;
  lots: number;
  entry_price: number;
  sl_price: number;
  tp_price: number;
  status: string;
  ticket: string;
  retcode: number;
  latency_ms: number | null;
  created_at: string;
  note: string | null;
}

export interface Mt5QueueSummary {
  pending_count: number;
  pending_queue_count?: number;
  place_limit_count: number;
  queued_count?: number;
  stale_queued_count?: number;
  placed_limit_count?: number;
  recent_retcode_errors?: number;
  avg_latency_ms: number | null;
  error_count: number;
  recent_errors: string[];
  bridge_connected: boolean;
  last_bridge_ts: number | null;
  orders: Mt5QueueOrder[];
}

export interface BotAgent {
  agent_id: string;
  desk_id: number;
  display_name: string;
  status: string;
  dialogue: string;
  metric: string;
  badge_color: string;
  timestamp: number;
  active_signal?: boolean;
}

export interface LogEntry {
  bot: BotId;
  level: 'ERROR' | 'WARN' | 'INFO';
  timestamp: string;
  message: string;
  source: string;
}

export interface BotSnapshot {
  id: BotId;
  name: string;
  symbol_group: string;
  node_state: NodeState;
  degraded_reason: string | null;
  status: ServiceHealth;
  metrics: BotMetrics;
  mt5_queue: Mt5QueueSummary;
  logs: LogEntry[];
  agents: BotAgent[];
  updated_at: number;
}

export interface ConsolidatedMetrics {
  net_pnl_usd: number;
  daily_pnl_usd: number;
  floating_pnl_usd: number;
  open_trades: number;
  pending_mt5_orders: number;
  active_bots: number;
  total_bots: number;
  avg_latency_ms: number | null;
  bridge_status: 'online' | 'degraded' | 'offline';
}

export interface HubSnapshot {
  timestamp: number;
  consolidated: ConsolidatedMetrics;
  bots: Record<BotId, BotSnapshot>;
  all_orders: Mt5QueueOrder[];
  all_logs: LogEntry[];
}

export interface ControlResponse {
  ok: boolean;
  bot: string;
  action: string;
  service: string;
  killswitch_active: boolean;
  message: string;
  active_state: string;
}

export const STATE_COLORS: Record<NodeState, string> = {
  healthy: '#10b981',
  degraded: '#f59e0b',
  down: '#ef4444',
};
