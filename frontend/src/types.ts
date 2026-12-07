export type BotId = 'oro' | 'btc' | 'deriv';
export type NodeState = 'healthy' | 'degraded' | 'down';
export type ControlAction = 'start' | 'stop' | 'restart' | 'killswitch';
export type GlobalControlState = 'RUNNING' | 'PAUSED' | 'SAFE_MODE' | 'MT5_OFFLINE' | 'KILL_SWITCH';
export type OrchestratorCommandType =
  | 'PAUSE_ALL'
  | 'RESUME_ALL'
  | 'PAUSE_ENGINE'
  | 'RESUME_ENGINE'
  | 'RECONCILE'
  | 'CIRCUIT_BREAKER'
  | 'RESOLVE_ANOMALY';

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

export interface ControlPlaneState {
  id: number;
  global_state: GlobalControlState;
  btc_enabled: number;
  gold_enabled: number;
  deriv_enabled: number;
  max_daily_dd_usd: number;
  max_engine_dd_usd: number;
  mt5_latency_warn_ms: number;
  mt5_latency_crit_ms: number;
  state_reason: string | null;
  updated_at: string | null;
}

export interface EngineHeartbeat {
  engine: 'btc' | 'gold' | 'deriv';
  pid: number | null;
  last_heartbeat_ts: number | null;
  loop_latency_ms: number | null;
  floating_pnl_usd: number;
  daily_realized_pnl_usd: number;
  open_positions: number;
  pending_orders: number;
  status: string;
  meta?: Record<string, unknown>;
}

export interface AggregatedRisk {
  daily_realized_pnl_usd: number;
  floating_pnl_usd: number;
  total_daily_pnl_usd: number;
  daily_drawdown_usd: number;
  max_daily_dd_usd: number;
  max_engine_dd_usd: number;
  dd_utilization_pct: number;
  per_engine: Record<
    string,
    {
      daily_realized_pnl_usd: number;
      floating_pnl_usd: number;
      total_daily_pnl_usd: number;
      drawdown_usd: number;
    }
  >;
}

export interface OrchestratorAnomaly {
  id: number;
  fingerprint: string;
  engine: string;
  severity: 'INFO' | 'WARN' | 'CRITICAL';
  code: string;
  title: string;
  root_cause: string;
  suggested_action: string;
  active: number;
  occurrences: number;
  first_seen_at: string;
  last_seen_at: string;
}

export interface OrchestratorCommand {
  id: number;
  target_engine: string;
  command: string;
  payload_json: string | null;
  status: 'PENDING' | 'ACK' | 'EXECUTED' | 'FAILED';
  issued_by: string | null;
  created_at: string;
  ack_at: string | null;
  result_msg: string | null;
}

export interface OrchestratorHealth {
  control_plane: ControlPlaneState;
  heartbeats: Record<string, EngineHeartbeat>;
  aggregated_risk: AggregatedRisk;
  active_anomalies: OrchestratorAnomaly[];
  commands: OrchestratorCommand[];
}

export interface HubSnapshot {
  timestamp: number;
  consolidated: ConsolidatedMetrics;
  bots: Record<BotId, BotSnapshot>;
  all_orders: Mt5QueueOrder[];
  all_logs: LogEntry[];
  orchestrator?: OrchestratorHealth | null;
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
