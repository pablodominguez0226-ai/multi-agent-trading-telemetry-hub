import {
  AlertTriangle,
  CheckCircle2,
  Pause,
  Play,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import { useState } from 'react';
import type {
  GlobalControlState,
  HubSnapshot,
  OrchestratorCommandType,
} from '../types';

interface OrchestratorPanelProps {
  snapshot: HubSnapshot | null;
  onCommand: (
    command: OrchestratorCommandType,
    opts?: {
      engine?: string;
      fingerprint?: string;
      anomaly_id?: number;
      reason?: string;
    }
  ) => Promise<{ ok: boolean; action: string; message: string }>;
}

const STATE_BADGE_STYLES: Record<GlobalControlState, string> = {
  RUNNING: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40',
  PAUSED: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
  SAFE_MODE: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
  MT5_OFFLINE: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
  KILL_SWITCH: 'bg-rose-600/30 text-rose-200 border-rose-500/60',
};

const SEV_STYLES: Record<string, string> = {
  CRITICAL: 'bg-rose-500/20 text-rose-300 border-rose-500/40',
  WARN: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
  INFO: 'bg-sky-500/20 text-sky-300 border-sky-500/40',
};

export function OrchestratorPanel({ snapshot, onCommand }: OrchestratorPanelProps) {
  const [busy, setBusy] = useState(false);
  const [confirmBreaker, setConfirmBreaker] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);

  const orch = snapshot?.orchestrator;
  const cp = orch?.control_plane;
  const risk = orch?.aggregated_risk;
  const anomalies = orch?.active_anomalies ?? [];
  const heartbeats = orch?.heartbeats ?? {};
  const commands = orch?.commands ?? [];

  const globalState: GlobalControlState = cp?.global_state ?? 'RUNNING';
  const ddUsd = risk?.daily_drawdown_usd ?? 0;
  const maxDd = risk?.max_daily_dd_usd ?? 150;
  const utilPct = Math.min(100, Math.max(0, risk?.dd_utilization_pct ?? 0));
  const totalDaily = risk?.total_daily_pnl_usd ?? 0;

  const runCmd = async (
    command: OrchestratorCommandType,
    opts?: {
      engine?: string;
      fingerprint?: string;
      anomaly_id?: number;
      reason?: string;
    }
  ) => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await onCommand(command, opts);
      setFeedback({ ok: true, text: res.message || `${command} ejecutado` });
      setConfirmBreaker(false);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : 'Error ejecutando comando',
      });
    } finally {
      setBusy(false);
    }
  };

  if (!orch) {
    return (
      <div className="h-full flex items-center justify-center p-4 font-mono text-xs text-slate-400">
        Esperando telemetría del Orquestador...
      </div>
    );
  }

  return (
    <div className="h-full overflow-y-auto p-3 space-y-3 font-mono text-[11px]">
      {/* Master State & Engine Chips */}
      <div className="flex flex-wrap items-center justify-between gap-2 bg-[#181b20] border border-slate-800 rounded-md p-2.5">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span
              className={`px-2 py-0.5 rounded border text-[10px] font-bold ${
                STATE_BADGE_STYLES[globalState] ?? STATE_BADGE_STYLES.PAUSED
              }`}
            >
              {globalState}
            </span>
            <span className="text-[10px] text-slate-400">
              Anomalías: <strong className="text-slate-200">{anomalies.length}</strong>
            </span>
          </div>
          {cp?.state_reason && (
            <div className="text-[10px] text-slate-400 mt-1 truncate" title={cp.state_reason}>
              {cp.state_reason}
            </div>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          {(['gold', 'btc', 'deriv'] as const).map((eng) => {
            const enabled =
              eng === 'btc'
                ? cp?.btc_enabled === 1
                : eng === 'gold'
                ? cp?.gold_enabled === 1
                : cp?.deriv_enabled === 1;
            const hb = heartbeats[eng];
            return (
              <button
                key={eng}
                type="button"
                disabled={busy}
                onClick={() =>
                  runCmd(enabled ? 'PAUSE_ENGINE' : 'RESUME_ENGINE', { engine: eng })
                }
                title={
                  enabled
                    ? `Pausar ${eng.toUpperCase()} (pos=${hb?.open_positions ?? 0})`
                    : `Reanudar ${eng.toUpperCase()}`
                }
                className={`px-2 py-1 rounded border text-[10px] uppercase font-semibold transition flex items-center gap-1 ${
                  enabled
                    ? 'bg-emerald-500/10 border-emerald-500/35 text-emerald-300 hover:bg-emerald-500/20'
                    : 'bg-rose-500/10 border-rose-500/35 text-rose-300 hover:bg-rose-500/20'
                }`}
              >
                <span>{eng}</span>
                {enabled ? <Pause className="w-2.5 h-2.5" /> : <Play className="w-2.5 h-2.5" />}
              </button>
            );
          })}
        </div>
      </div>

      {/* Aggregated Daily Risk Guard Bar */}
      <div className="bg-[#181b20] border border-slate-800 rounded-md p-2.5 space-y-1.5">
        <div className="flex items-center justify-between text-[10px]">
          <span className="text-slate-400 uppercase tracking-wider">
            Riesgo Diario Agregado
          </span>
          <span className={totalDaily >= 0 ? 'text-emerald-400 font-bold' : 'text-rose-400 font-bold'}>
            {totalDaily >= 0 ? '+' : ''}${totalDaily.toFixed(2)} · DD ${ddUsd.toFixed(2)} / ${maxDd.toFixed(0)} ({utilPct.toFixed(0)}%)
          </span>
        </div>
        <div className="w-full h-2 bg-slate-900 rounded-full overflow-hidden border border-slate-800">
          <div
            className={`h-full transition-all ${
              utilPct >= 80
                ? 'bg-rose-500'
                : utilPct >= 45
                ? 'bg-amber-400'
                : 'bg-emerald-500'
            }`}
            style={{ width: `${Math.max(utilPct, 2)}%` }}
          />
        </div>
        <div className="flex items-center justify-between text-[10px] text-slate-500">
          <span>Realizado: ${(risk?.daily_realized_pnl_usd ?? 0).toFixed(2)}</span>
          <span>Flotante: ${(risk?.floating_pnl_usd ?? 0).toFixed(2)}</span>
          <span>Límite Motor: ${(risk?.max_engine_dd_usd ?? 75).toFixed(0)}</span>
        </div>
      </div>

      {/* Protected Global Control Buttons */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-1.5">
        <button
          type="button"
          disabled={busy}
          onClick={() => runCmd('PAUSE_ALL')}
          className="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/40 text-amber-200 font-semibold transition disabled:opacity-50"
        >
          <Pause className="w-3.5 h-3.5" />
          Pausar Todo
        </button>

        <button
          type="button"
          disabled={busy}
          onClick={() => runCmd('RESUME_ALL')}
          className="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/40 text-emerald-200 font-semibold transition disabled:opacity-50"
        >
          <Play className="w-3.5 h-3.5" />
          Reanudar Todo
        </button>

        <button
          type="button"
          disabled={busy}
          onClick={() => runCmd('RECONCILE')}
          className="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded bg-sky-500/15 hover:bg-sky-500/25 border border-sky-500/40 text-sky-200 font-semibold transition disabled:opacity-50"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Reconciliar MT5
        </button>

        {!confirmBreaker ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => setConfirmBreaker(true)}
            className="flex items-center justify-center gap-1.5 px-2.5 py-1.5 rounded bg-rose-500/20 hover:bg-rose-500/30 border border-rose-500/50 text-rose-200 font-semibold transition disabled:opacity-50"
          >
            <ShieldAlert className="w-3.5 h-3.5" />
            Circuit Breaker
          </button>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={() => runCmd('CIRCUIT_BREAKER', { reason: 'Activación manual desde UI' })}
            className="flex items-center justify-center gap-1 px-2 py-1.5 rounded bg-rose-600 hover:bg-rose-500 border border-rose-400 text-white font-bold animate-pulse transition disabled:opacity-50"
          >
            <ShieldAlert className="w-3.5 h-3.5" />
            Confirmar KILL
          </button>
        )}
      </div>

      {feedback && (
        <div
          className={`px-2.5 py-1.5 rounded border text-[10px] ${
            feedback.ok
              ? 'bg-emerald-500/10 border-emerald-500/35 text-emerald-300'
              : 'bg-rose-500/10 border-rose-500/35 text-rose-300'
          }`}
        >
          {feedback.text}
        </div>
      )}

      {/* Diagnosed Active Anomalies */}
      <div className="space-y-1.5">
        <div className="text-[10px] text-slate-400 uppercase tracking-wider">
          Anomalías Diagnosticadas ({anomalies.length})
        </div>
        {anomalies.length === 0 ? (
          <div className="flex items-center gap-2 p-2.5 rounded bg-[#181b20]/80 border border-slate-800 text-emerald-300/90 text-[11px]">
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            <span>Sin anomalías activas. Todos los motores y puentes MT5 nominales.</span>
          </div>
        ) : (
          anomalies.map((a) => (
            <div
              key={a.fingerprint}
              className="p-2.5 rounded bg-[#181b20] border border-slate-800 space-y-1"
            >
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                  <span
                    className={`px-1.5 py-0.5 rounded border text-[9px] font-bold ${
                      SEV_STYLES[a.severity] ?? SEV_STYLES.INFO
                    }`}
                  >
                    {a.severity}
                  </span>
                  <span className="text-white font-semibold truncate">{a.title}</span>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <span className="text-[9px] text-slate-500">
                    {a.engine.toUpperCase()} · x{a.occurrences}
                  </span>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => runCmd('RESOLVE_ANOMALY', { fingerprint: a.fingerprint })}
                    className="px-1.5 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 text-[9px] border border-slate-700"
                  >
                    Resolver
                  </button>
                </div>
              </div>
              <div className="text-[10px] text-slate-300">
                <span className="text-slate-500">Causa raíz:</span> {a.root_cause}
              </div>
              <div className="text-[10px] text-sky-300/90">
                <span className="text-slate-500">Acción:</span> {a.suggested_action}
              </div>
            </div>
          ))
        )}
      </div>

      {/* Recent Commands */}
      {commands.length > 0 && (
        <div className="space-y-1">
          <div className="text-[10px] text-slate-400 uppercase tracking-wider">
            Últimos Comandos ({Math.min(commands.length, 5)})
          </div>
          <div className="space-y-1">
            {commands.slice(0, 5).map((c) => (
              <div
                key={c.id}
                className="flex items-center justify-between gap-2 px-2 py-1 rounded bg-[#14171d] border border-slate-800/80 text-[10px]"
              >
                <span className="text-slate-200 truncate">
                  <strong className="text-sky-300">{c.command}</strong> → {c.target_engine.toUpperCase()}
                  {c.result_msg ? ` · ${c.result_msg}` : ''}
                </span>
                <span className="text-[9px] text-slate-400 shrink-0">
                  {c.status} · {c.issued_by || 'sys'}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
