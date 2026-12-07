import {
  AlertTriangle,
  ArrowLeft,
  Bot,
  Play,
  Power,
  RotateCw,
  ShieldAlert,
  Square,
  X,
} from 'lucide-react';
import { useState } from 'react';
import {
  STATE_COLORS,
  type BotId,
  type BotSnapshot,
  type ControlAction,
  type HubSnapshot,
} from '../types';

interface BotInspectorProps {
  snapshot: HubSnapshot | null;
  selectedBot: BotId | 'all';
  selectedAgentId?: string | null;
  onSelectBot: (target: BotId | 'all') => void;
  onSelectAgent?: (agentId: string | null) => void;
  onClose?: () => void;
  onControl: (bot: BotId, action: ControlAction) => Promise<void>;
}

function formatUptime(sec: number): string {
  if (!sec || sec <= 0) return '0s';
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m ${sec % 60}s`;
}

export function BotInspector({
  snapshot,
  selectedBot,
  selectedAgentId = null,
  onSelectBot,
  onSelectAgent,
  onClose,
  onControl,
}: BotInspectorProps) {
  const [pendingConfirm, setPendingConfirm] = useState<{
    bot: BotId;
    action: ControlAction;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const executeConfirmed = async () => {
    if (!pendingConfirm) return;
    setBusy(true);
    setFeedback(null);
    try {
      await onControl(pendingConfirm.bot, pendingConfirm.action);
      setFeedback({
        ok: true,
        text: `${pendingConfirm.bot.toUpperCase()}: ${pendingConfirm.action} ejecutado.`,
      });
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : 'Error ejecutando comando',
      });
    } finally {
      setBusy(false);
      setPendingConfirm(null);
    }
  };

  if (!snapshot) {
    return (
      <aside className="pointer-events-auto w-full lg:w-96 bg-slate-950/85 border border-slate-800 rounded-lg p-4 backdrop-blur-md">
        <div className="text-xs font-mono text-slate-400">Esperando stream de telemetría...</div>
      </aside>
    );
  }

  // Global view lists all 3 bots concisely + MT5 Bridge summary
  if (selectedBot === 'all') {
    const bots = (['oro', 'btc', 'deriv'] as BotId[]).map((id) => snapshot.bots[id]).filter(Boolean);
    const bridgeSt = snapshot.consolidated.bridge_status;
    const bridgeBadge =
      bridgeSt === 'online'
        ? { label: 'HEALTHY', cls: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40' }
        : bridgeSt === 'degraded'
        ? { label: 'DEGRADED', cls: 'bg-amber-500/20 text-amber-300 border-amber-500/40' }
        : { label: 'OFFLINE', cls: 'bg-rose-500/20 text-rose-300 border-rose-500/40' };

    return (
      <aside className="pointer-events-auto w-full h-full bg-[#12151b]/96 border border-slate-800 rounded-lg p-4 backdrop-blur-md flex flex-col gap-3 overflow-y-auto">
        <div className="flex items-center justify-between border-b border-slate-800 pb-2 gap-2">
          <div>
            <div className="text-[10px] font-mono text-slate-400 uppercase tracking-widest">
              MT5 BRIDGE OVERVIEW
            </div>
            <h2 className="text-sm font-bold text-white">Estado Global de Nodos</h2>
          </div>
          <div className="flex items-center gap-1.5">
            <span className={`text-[10px] font-mono px-2 py-0.5 rounded border font-semibold ${bridgeBadge.cls}`}>
              {bridgeBadge.label}
            </span>
            {onClose && (
              <button
                type="button"
                onClick={onClose}
                className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-800 transition"
                aria-label="Cerrar panel"
              >
                <X className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

        {/* MT5 Bridge Latency & Open Positions Summary */}
        <div className="grid grid-cols-3 gap-2 bg-[#181b20] border border-slate-800 rounded-md p-2 font-mono text-[11px]">
          <div>
            <div className="text-[9px] text-slate-500">COLA SIN PROC.</div>
            <div className={snapshot.consolidated.pending_mt5_orders > 0 ? 'text-amber-300 font-bold' : 'text-emerald-400 font-bold'}>
              {snapshot.consolidated.pending_mt5_orders}
            </div>
          </div>
          <div>
            <div className="text-[9px] text-slate-500">POS. ABIERTAS</div>
            <div className="text-sky-300 font-bold">{snapshot.consolidated.open_trades}</div>
          </div>
          <div>
            <div className="text-[9px] text-slate-500">LATENCIA AVG</div>
            <div className="text-slate-200 font-bold">
              {snapshot.consolidated.avg_latency_ms != null
                ? `${snapshot.consolidated.avg_latency_ms}ms`
                : 'EA Sync'}
            </div>
          </div>
        </div>

        <div className="space-y-2.5">
          {bots.map((b) => {
            const color = STATE_COLORS[b.node_state];
            return (
              <div
                key={b.id}
                onClick={() => onSelectBot(b.id)}
                className="p-3 rounded-md bg-[#181b20]/90 border border-slate-800 hover:border-slate-600 cursor-pointer transition"
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="w-2.5 h-2.5 rounded-full" style={{ backgroundColor: color }} />
                    <span className="font-bold text-sm text-white">{b.name}</span>
                  </div>
                  <span className="text-[11px] font-mono text-slate-400">
                    {b.status.active_state}/{b.status.sub_state}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-2 mt-2 text-xs font-mono">
                  <div>
                    <div className="text-[10px] text-slate-500">NET PNL</div>
                    <div className={b.metrics.net_pnl_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'}>
                      ${b.metrics.net_pnl_usd.toFixed(2)}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500">WIN RATE</div>
                    <div className="text-slate-200">{b.metrics.win_rate_pct.toFixed(1)}%</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500">RAM / CPU</div>
                    <div className="text-slate-200">
                      {b.status.ram_mb.toFixed(0)}M · {b.status.cpu_percent.toFixed(1)}%
                    </div>
                  </div>
                </div>

                {b.degraded_reason && (
                  <div className="mt-2 text-[11px] font-mono text-amber-300 truncate">
                    ! {b.degraded_reason}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        <div className="text-[11px] font-mono text-slate-400 pt-1">
          Haz clic en cualquier oficina, agente, pantalla o rack para inspeccionar telemetría y controles.
        </div>
      </aside>
    );
  }

  const bot: BotSnapshot = snapshot.bots[selectedBot];
  const color = STATE_COLORS[bot.node_state];
  const queuedCmds =
    bot.mt5_queue.pending_queue_count ??
    bot.mt5_queue.queued_count ??
    bot.mt5_queue.pending_count;
  const activeLimits = bot.mt5_queue.placed_limit_count ?? bot.mt5_queue.place_limit_count;
  const recentRetcodeErrs = bot.mt5_queue.recent_retcode_errors ?? 0;

  return (
    <aside className="pointer-events-auto w-full h-full bg-[#12151b]/96 border border-slate-800 rounded-lg p-4 backdrop-blur-md flex flex-col gap-3 overflow-y-auto">
      {/* Header */}
      <div className="flex items-start justify-between border-b border-slate-800 pb-2.5 gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <button
              type="button"
              onClick={() => onSelectBot('all')}
              className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-[10px] font-mono text-slate-300 transition"
            >
              <ArrowLeft className="w-3 h-3" /> Global
            </button>
            <span className="text-[10px] font-mono text-slate-400 uppercase tracking-widest truncate">
              {bot.status.service_name}
            </span>
          </div>
          <h2 className="text-base font-bold text-white flex items-center gap-2">
            <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ backgroundColor: color }} />
            <span className="truncate">{bot.name}</span>
          </h2>
          <div className="text-[11px] font-mono text-slate-400 mt-0.5">{bot.symbol_group}</div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span
            className="text-[11px] font-mono px-2 py-0.5 rounded uppercase font-semibold"
            style={{
              backgroundColor: `${color}22`,
              color,
              border: `1px solid ${color}55`,
            }}
          >
            {bot.status.killswitch_active ? 'KILL-SWITCH ON' : bot.status.active_state}
          </span>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-800 transition"
              aria-label="Cerrar panel"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {bot.degraded_reason && (
        <div className="flex items-start gap-2 p-2.5 rounded bg-amber-500/10 border border-amber-500/30 text-amber-200 text-xs font-mono">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-400" />
          <span>{bot.degraded_reason}</span>
        </div>
      )}

      {/* Systemd Health Grid */}
      <div className="grid grid-cols-4 gap-2 bg-slate-900/75 border border-slate-800 rounded-md p-2.5 font-mono text-xs">
        <div>
          <div className="text-[10px] text-slate-500">PID</div>
          <div className="text-slate-100">{bot.status.pid ?? '—'}</div>
        </div>
        <div>
          <div className="text-[10px] text-slate-500">CPU</div>
          <div className="text-slate-100">{bot.status.cpu_percent.toFixed(1)}%</div>
        </div>
        <div>
          <div className="text-[10px] text-slate-500">RAM</div>
          <div className="text-slate-100">{bot.status.ram_mb.toFixed(1)} MB</div>
        </div>
        <div>
          <div className="text-[10px] text-slate-500">UPTIME</div>
          <div className="text-slate-100">{formatUptime(bot.status.uptime_seconds)}</div>
        </div>
      </div>

      {/* Trading Metrics */}
      <div className="grid grid-cols-2 gap-2 font-mono text-xs">
        <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
          <div className="text-[10px] text-slate-400">NET PNL</div>
          <div
            className={`text-sm font-bold ${
              bot.metrics.net_pnl_usd >= 0 ? 'text-emerald-400' : 'text-rose-400'
            }`}
          >
            {bot.metrics.net_pnl_usd >= 0 ? '+' : ''}${bot.metrics.net_pnl_usd.toFixed(2)}
          </div>
          <div className="text-[10px] text-slate-500 mt-0.5">
            Daily: ${bot.metrics.daily_pnl_usd.toFixed(2)}
          </div>
        </div>

        <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
          <div className="text-[10px] text-slate-400">WIN RATE / DD</div>
          <div className="text-sm font-bold text-slate-100">
            {bot.metrics.win_rate_pct.toFixed(1)}%{' '}
            <span className="text-xs text-rose-400">(-{bot.metrics.drawdown_pct.toFixed(1)}%)</span>
          </div>
          <div className="text-[10px] text-slate-500 mt-0.5">
            Trades: {bot.metrics.total_trades} · Open: {bot.metrics.open_trades}
          </div>
        </div>

        <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
          <div className="text-[10px] text-slate-400">COLA / LIMIT ACTIVAS</div>
          <div className="text-sm font-bold text-amber-300">
            {queuedCmds}{' '}
            <span className="text-xs text-emerald-400">({activeLimits} LIMIT)</span>
          </div>
          <div className="text-[10px] text-slate-500 mt-0.5">
            Latencia: {bot.mt5_queue.avg_latency_ms != null ? `${bot.mt5_queue.avg_latency_ms} ms` : 'N/A'}
          </div>
        </div>

        <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
          <div className="text-[10px] text-slate-400">RETCODE ERR (15m / HIST)</div>
          <div
            className={`text-sm font-bold ${
              recentRetcodeErrs > 0 ? 'text-rose-400' : 'text-emerald-400'
            }`}
          >
            {recentRetcodeErrs}{' '}
            <span className="text-xs text-slate-500">/ {bot.mt5_queue.error_count}</span>
          </div>
          <div className="text-[10px] text-slate-500 mt-0.5">
            Bridge: {bot.mt5_queue.bridge_connected ? 'CONNECTED' : 'IDLE/TG'}
          </div>
        </div>
      </div>

      {/* Sub-Agents Inside Office */}
      {bot.agents && bot.agents.length > 0 && (
        <div className="border-t border-slate-800 pt-2.5">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-[10px] font-mono text-slate-400 uppercase tracking-widest flex items-center gap-1.5">
              <Bot className="w-3.5 h-3.5 text-sky-400" /> Sub-Agentes ({bot.agents.length})
            </span>
          </div>
          <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
            {bot.agents.map((ag) => {
              const st = (ag.status || 'IDLE').toUpperCase();
              const isOff = st === 'OFFLINE' || st === 'STOPPED';
              const isExec = Boolean(ag.active_signal) || st === 'EXECUTING' || st === 'ACTIVE';
              const isFocused = selectedAgentId === ag.agent_id;
              const pillClass = isOff
                ? 'bg-rose-500/20 text-rose-300 border-rose-500/40'
                : isExec
                ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40'
                : 'bg-amber-500/15 text-amber-300 border-amber-500/35';
              return (
                <div
                  key={ag.agent_id}
                  onClick={() => onSelectAgent?.(isFocused ? null : ag.agent_id)}
                  className={`p-2 rounded border text-[11px] cursor-pointer transition ${
                    isFocused
                      ? 'bg-blue-950/45 border-blue-400 ring-1 ring-blue-400/50'
                      : 'bg-slate-900/75 border-slate-800/90 hover:border-slate-600'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-slate-100">
                      {ag.display_name}
                    </span>
                    <span className={`text-[9px] font-mono px-1.5 py-0.2 rounded border uppercase shrink-0 ${pillClass}`}>
                      {st}
                    </span>
                  </div>
                  <p className="text-slate-300 text-[10px] mt-0.5 leading-snug break-words">
                    {ag.dialogue}
                  </p>
                  {ag.metric && (
                    <div className="text-[9px] font-mono text-slate-400 mt-1">{ag.metric}</div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Recent Orders Quick View */}
      {bot.mt5_queue.orders && bot.mt5_queue.orders.length > 0 && (
        <div className="border-t border-slate-800 pt-2.5">
          <div className="text-[10px] font-mono text-slate-400 uppercase tracking-widest mb-1.5">
            Últimas Órdenes ({Math.min(4, bot.mt5_queue.orders.length)} / {bot.mt5_queue.orders.length})
          </div>
          <div className="space-y-1 font-mono text-[10px]">
            {bot.mt5_queue.orders.slice(0, 4).map((o) => (
              <div
                key={`${o.bot}-${o.id}`}
                className="flex items-center justify-between gap-2 px-2 py-1 rounded bg-slate-900/60 border border-slate-800/70"
              >
                <span className="text-slate-200 truncate">
                  {o.symbol} {o.action} {o.entry_price > 0 ? `@ ${o.entry_price.toFixed(2)}` : ''}
                </span>
                <span className="text-slate-400 shrink-0">
                  {o.ticket ? `#${o.ticket.slice(-6)} · ` : ''}
                  <span className="text-sky-300">{o.status}</span>
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Administrative Controls */}
      <div className="border-t border-slate-800 pt-3">
        <div className="text-[10px] font-mono text-slate-400 uppercase tracking-widest mb-2">
          Control Administrativo (systemd)
        </div>
        <div className="grid grid-cols-2 gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => setPendingConfirm({ bot: bot.id, action: 'start' })}
            className="flex items-center justify-center gap-1.5 px-2.5 py-2 rounded bg-emerald-600/20 hover:bg-emerald-600/35 border border-emerald-500/40 text-emerald-300 text-xs font-mono font-semibold transition"
          >
            <Play className="w-3.5 h-3.5" /> Start
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setPendingConfirm({ bot: bot.id, action: 'restart' })}
            className="flex items-center justify-center gap-1.5 px-2.5 py-2 rounded bg-sky-600/20 hover:bg-sky-600/35 border border-sky-500/40 text-sky-300 text-xs font-mono font-semibold transition"
          >
            <RotateCw className="w-3.5 h-3.5" /> Restart
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setPendingConfirm({ bot: bot.id, action: 'stop' })}
            className="flex items-center justify-center gap-1.5 px-2.5 py-2 rounded bg-amber-600/20 hover:bg-amber-600/35 border border-amber-500/40 text-amber-300 text-xs font-mono font-semibold transition"
          >
            <Square className="w-3.5 h-3.5" /> Stop
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setPendingConfirm({ bot: bot.id, action: 'killswitch' })}
            className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded border text-xs font-mono font-semibold transition ${
              bot.status.killswitch_active
                ? 'bg-emerald-600/30 hover:bg-emerald-600/45 border-emerald-400 text-emerald-200'
                : 'bg-rose-600/25 hover:bg-rose-600/45 border-rose-500/60 text-rose-200'
            }`}
          >
            {bot.status.killswitch_active ? (
              <>
                <Power className="w-3.5 h-3.5" /> Release Kill
              </>
            ) : (
              <>
                <ShieldAlert className="w-3.5 h-3.5" /> Kill-Switch
              </>
            )}
          </button>
        </div>

        {/* Inline Confirmation Prompt */}
        {pendingConfirm && (
          <div className="mt-2.5 p-2.5 rounded bg-rose-950/70 border border-rose-500/50 text-xs font-mono">
            <div className="text-rose-200 font-semibold">
              Confirmar {pendingConfirm.action.toUpperCase()} en {pendingConfirm.bot.toUpperCase()}?
            </div>
            <div className="flex items-center gap-2 mt-2">
              <button
                type="button"
                disabled={busy}
                onClick={executeConfirmed}
                className="px-3 py-1 rounded bg-rose-600 hover:bg-rose-500 text-white font-semibold"
              >
                {busy ? 'Ejecutando...' : 'Confirmar'}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => setPendingConfirm(null)}
                className="px-3 py-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
              >
                Cancelar
              </button>
            </div>
          </div>
        )}

        {feedback && (
          <div
            className={`mt-2 p-2 rounded text-[11px] font-mono border ${
              feedback.ok
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                : 'bg-rose-500/10 border-rose-500/30 text-rose-300'
            }`}
          >
            {feedback.text}
          </div>
        )}
      </div>
    </aside>
  );
}
