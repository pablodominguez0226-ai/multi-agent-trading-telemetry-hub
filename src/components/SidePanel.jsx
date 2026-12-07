import React, { useEffect, useRef } from "react";
import { Activity, MessageSquare, Radio, ShieldCheck, UserCheck } from "lucide-react";
import { formatPnlPct, formatPnlUsd, getPnlColorClass, normalizeUsd } from "../utils/pnl";
import { DEFAULT_AGENT_APPEARANCE, resolveAgentAppearance } from "../pixel/sprites";

export default function SidePanel({
  roomConfig,
  roomState,
  promoMode,
  viewMode,
  selectedAgent,
  onClearAgent,
  chatLogs,
}) {
  const m = roomState?.metrics || {};
  const ops = Array.isArray(roomState?.operations) ? roomState.operations : [];
  const agents = Array.isArray(roomState?.agents) ? roomState.agents : [];
  const chatBottomRef = useRef(null);

  const isPaused = roomState?.system_status === "PAUSED";
  const isSynthRoom = roomConfig.id === "synth";
  const shieldAgent = agents.find((a) => a?.status === "shield_active");
  const selectedAgentIndex = selectedAgent
    ? Math.max(0, agents.findIndex((a) => a?.id === selectedAgent?.id))
    : 0;
  const selectedAppearance = selectedAgent
    ? resolveAgentAppearance(selectedAgent, selectedAgentIndex)
    : DEFAULT_AGENT_APPEARANCE;
  const selectedAccent =
    selectedAgent?.accent ||
    selectedAppearance?.tie?.main ||
    DEFAULT_AGENT_APPEARANCE.tie.main;
  const netPnl = normalizeUsd(m.net_pnl_usd);
  const realPnl = normalizeUsd(m.realized_pnl_usd);
  const flotPnl = normalizeUsd(m.floating_pnl_usd);
  const pnlPct = normalizeUsd(m.pnl_pct);
  const showBalance = !promoMode && m.balance_usd !== undefined;

  useEffect(() => {
    chatBottomRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [chatLogs?.length]);

  const containerLayout =
    viewMode === "vertical"
      ? "w-full flex-1 min-h-0"
      : "w-full lg:w-[360px] xl:w-[380px] shrink-0 h-full";

  return (
    <aside
      className={`flex flex-col gap-2.5 overflow-y-auto border-t-2 lg:border-t-0 lg:border-l-2 border-slate-800/90 bg-[#080c16] p-3 font-mono text-xs ${containerLayout}`}
    >
      {/* Promo Seal Banner */}
      {promoMode && (
        <div className="flex items-center justify-between border-2 border-amber-500/60 bg-amber-950/35 px-2.5 py-1.5 text-[11px] font-bold text-amber-200">
          <span className="flex items-center gap-1.5">
            <Radio className="h-3.5 w-3.5 animate-pulse text-rose-400" />
            LIVE AI QUANT FLOOR
          </span>
          <span className="text-[10px] text-amber-300/80">16-BIT ENGINE</span>
        </div>
      )}

      {/* PnL & Core Quantitative Metrics Card */}
      <div className="pixel-border border-2 border-slate-700/80 bg-slate-950/90 p-3">
        <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-2">
          <div>
            <div className="text-[11px] font-bold tracking-wider" style={{ color: roomConfig.accent }}>
              {roomConfig.title}
            </div>
            {!promoMode && (
              <div className="text-[10px] text-slate-400">{roomConfig.subtitle}</div>
            )}
          </div>
          <span
            className={`border px-2 py-0.5 text-[10px] font-bold ${
              isPaused
                ? "border-rose-500/60 bg-rose-500/15 text-rose-300"
                : "border-emerald-500/60 bg-emerald-500/15 text-emerald-300"
            }`}
          >
            {roomState?.system_status || "ACTIVE"}
          </span>
        </div>

        {/* NET PNL USD + Realized / Floating Breakdown */}
        <div className="border border-slate-800 bg-slate-900/75 p-2.5">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="text-[10px] text-slate-400">NET PNL USD</div>
              <div className={`mt-0.5 text-lg font-bold leading-none ${getPnlColorClass(netPnl)}`}>
                {formatPnlUsd(netPnl)}
              </div>
              {pnlPct !== 0 && (
                <div className={`mt-1 text-[10px] font-bold ${getPnlColorClass(pnlPct)}`}>
                  {formatPnlPct(pnlPct)}
                </div>
              )}
            </div>
            <div className="text-right text-[10px]">
              <div className="text-slate-400">
                Real:{" "}
                <span className={`font-bold ${getPnlColorClass(realPnl)}`}>
                  {formatPnlUsd(realPnl)}
                </span>
              </div>
              <div className="mt-0.5 text-slate-400">
                Flot:{" "}
                <span className={`font-bold ${getPnlColorClass(flotPnl)}`}>
                  {formatPnlUsd(flotPnl)}
                </span>
              </div>
              {showBalance && (
                <div className="mt-1 text-slate-300">
                  Eq: ${Number(m.balance_usd).toLocaleString("en-US", { minimumFractionDigits: 2 })}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Win Rate, R:R, Score */}
        <div className="mt-2 grid grid-cols-3 gap-2">
          <div className="border border-slate-800 bg-slate-900/75 p-2">
            <div className="text-[9px] text-slate-400">WIN RATE</div>
            <div className="text-sm font-bold text-emerald-300">
              {Number(m.win_rate_pct ?? m.win_rate ?? 0).toFixed(1)}%
            </div>
          </div>
          <div className="border border-slate-800 bg-slate-900/75 p-2">
            <div className="text-[9px] text-slate-400">RATIO R:R</div>
            <div className="text-sm font-bold text-amber-300">
              1:{Number(m.rr_ratio || 1.65).toFixed(2)}
            </div>
          </div>
          <div className="border border-slate-800 bg-slate-900/75 p-2">
            <div className="text-[9px] text-slate-400">SCORE</div>
            <div className="text-sm font-bold text-cyan-300">
              {Number(m.score || 0).toFixed(0)}
              <span className="text-[10px] text-slate-500">/{Number(m.threshold || 75).toFixed(0)}</span>
            </div>
          </div>
        </div>

        {shieldAgent && (
          <div className="mt-2 flex items-center gap-2 border border-emerald-500/60 bg-emerald-950/60 px-2.5 py-1.5 text-[11px] text-emerald-200">
            <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
            <span className="font-bold">PROFIT-LOCK SHIELD ACTIVO</span>
          </div>
        )}
      </div>

      {/* Pinned Selected Analyst Card (on canvas click) */}
      {selectedAgent && (
        <div
          className="pixel-border border-2 bg-slate-950/95 p-3"
          style={{ borderColor: selectedAccent }}
        >
          <div className="flex items-center justify-between border-b border-slate-800 pb-1.5">
            <span className="flex items-center gap-1.5 font-bold text-cyan-300">
              <UserCheck className="h-3.5 w-3.5" style={{ color: selectedAccent }} />
              {selectedAgent?.name || "Analista"}
            </span>
            <button
              onClick={onClearAgent}
              className="border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-300 hover:text-white"
            >
              X
            </button>
          </div>
          <div className="mt-1.5 flex items-center justify-between text-[10px] text-slate-400">
            <span>{selectedAgent.role}</span>
            <span className="uppercase text-emerald-300">{selectedAgent.status}</span>
          </div>
          <p className="mt-1.5 border border-slate-800 bg-slate-900/75 p-2 text-[11px] leading-relaxed text-slate-100">
            {selectedAgent.thought}
          </p>
          {selectedAgent.metric && (
            <div className="mt-1.5 inline-block border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-amber-300">
              {selectedAgent.metric}
            </div>
          )}
        </div>
      )}

      {/* Active / Pending Operations with TP Progress & 45% Profit-Lock Marker */}
      <div className="pixel-border border-2 border-slate-700/80 bg-slate-950/90 p-3">
        <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-1.5">
          <span className="flex items-center gap-1.5 font-bold text-slate-200">
            <Activity className="h-3.5 w-3.5 text-emerald-400" />
            OPERACIONES ACTIVAS ({ops.length})
          </span>
          <span className="text-[10px] text-slate-400">
            {m.active_count || 0} ACT • {m.pending_count || 0} PEND
          </span>
        </div>

        {ops.length === 0 ? (
          <div className="border border-slate-800/80 bg-slate-900/50 p-2 text-[11px] text-slate-400">
            Sin órdenes abiertas. Analistas escaneando confluencias...
          </div>
        ) : (
          <div className="max-h-[190px] space-y-2 overflow-y-auto pr-1">
            {ops.slice(0, 6).map((op) => {
              const prog = Math.max(0, Math.min(100, Number(op.tp_progress_pct || 0)));
              const locked = Number(op.locked_profit_pct || 0);
              const isTriggered = op.status === "TRIGGERED" || op.status === "ACTIVE";
              return (
                <div key={op.id} className="border border-slate-800 bg-slate-900/75 p-2">
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-bold text-slate-100">
                      {op.symbol}{" "}
                      <span className={op.order_type?.includes("BUY") ? "text-emerald-400" : "text-rose-400"}>
                        {op.order_type}
                      </span>
                    </span>
                    <span
                      className={`px-1.5 py-0.5 text-[9px] font-bold ${
                        isTriggered
                          ? "bg-emerald-500/20 text-emerald-300"
                          : "bg-amber-500/20 text-amber-300"
                      }`}
                    >
                      {op.status}
                    </span>
                  </div>

                  <div className="mt-1 flex items-center justify-between text-[10px] text-slate-400">
                    <span>R:R 1:{Number(op.rr_ratio || 0).toFixed(2)}</span>
                    {op.score ? <span>Score {op.score}</span> : <span>{op.zone_source}</span>}
                  </div>

                  {/* TP Progress Bar with 45% Profit-Lock threshold indicator in Boom & Crash */}
                  <div className="mt-1.5">
                    <div className="mb-0.5 flex justify-between text-[10px]">
                      <span className="text-slate-400">
                        Avance TP {isSynthRoom ? "• Lock 45%" : ""}
                      </span>
                      <span className="font-bold text-cyan-300">
                        {Number(op.tp_progress_pct || 0).toFixed(1)}%
                      </span>
                    </div>
                    <div className="relative h-2.5 w-full bg-slate-800">
                      <div
                        className={`h-full transition-all duration-300 ${
                          op.profit_lock_active ? "bg-emerald-400" : "bg-cyan-400"
                        }`}
                        style={{ width: `${prog}%` }}
                      />
                      {isSynthRoom && (
                        <div
                          title="Umbral Profit-Lock 45% TP"
                          className="absolute top-0 bottom-0 w-0.5 bg-amber-400"
                          style={{ left: "45%" }}
                        />
                      )}
                    </div>
                  </div>

                  {locked > 0 && (
                    <div className="mt-1 flex items-center gap-1 text-[10px] font-bold text-emerald-300">
                      <ShieldCheck className="h-3 w-3" />
                      <span>+{locked.toFixed(1)}% TP Asegurado</span>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Bitácora de Sala (Live Chronological Agent Chat Transcript) */}
      <div className="pixel-border flex min-h-[190px] flex-1 flex-col border-2 border-slate-700/80 bg-slate-950/90 p-3">
        <div className="mb-2 flex items-center justify-between border-b border-slate-800 pb-1.5">
          <span className="flex items-center gap-1.5 font-bold text-slate-200">
            <MessageSquare className="h-3.5 w-3.5 text-cyan-400" />
            BITÁCORA DE SALA
          </span>
          <span className="text-[10px] text-slate-400">CHAT EN VIVO</span>
        </div>

        <div className="flex-1 space-y-1.5 overflow-y-auto pr-1">
          {!chatLogs || chatLogs.length === 0 ? (
            <div className="border border-slate-800/80 bg-slate-900/50 p-2 text-[11px] text-slate-400">
              Esperando diálogo de analistas en el piso...
            </div>
          ) : (
            chatLogs.map((entry) => (
              <div
                key={entry.id}
                className="border-l-2 bg-slate-900/65 px-2 py-1.5 text-[11px]"
                style={{ borderLeftColor: entry.tieColor || entry.accent || "#38bdf8" }}
              >
                <div className="flex items-center justify-between gap-1 text-[9px]">
                  <span
                    className="font-bold"
                    style={{ color: entry.tieColor || entry.accent || "#38bdf8" }}
                  >
                    {entry.agentName}
                  </span>
                  <span className="text-slate-500">
                    {entry.tag ? `${entry.tag} • ` : ""}
                    {entry.time}
                  </span>
                </div>
                <div className="mt-0.5 leading-snug text-slate-200">{entry.text}</div>
              </div>
            ))
          )}
          <div ref={chatBottomRef} />
        </div>
      </div>
    </aside>
  );
}
