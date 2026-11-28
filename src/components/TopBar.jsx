import React from "react";
import { ROOMS, ROOM_ORDER, VIEW_PRESETS } from "../config/rooms";
import { formatPnlUsd, getPnlBadgeClass, normalizeUsd } from "../utils/pnl";
import { Film, Monitor, Radio, Sparkles } from "lucide-react";

export default function TopBar({
  activeRoom,
  onSelectRoom,
  roomsData,
  viewMode,
  onSelectViewMode,
  promoMode,
  onTogglePromo,
}) {
  const globalPnl = ROOM_ORDER.reduce(
    (sum, id) => sum + Number(roomsData[id]?.metrics?.net_pnl_usd || 0),
    0
  );

  return (
    <header className="z-20 shrink-0 border-b-2 border-slate-800/90 bg-slate-950/95 px-3 py-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {/* 3-Room Selector + Global Net PnL */}
        <div className="flex flex-wrap items-center gap-2">
          {ROOM_ORDER.map((id) => {
            const room = ROOMS[id];
            const data = roomsData[id];
            const status = data?.system_status || "ACTIVE";
            const isPaused = status === "PAUSED";
            const isSelected = activeRoom === id;
            const roomPnl = normalizeUsd(data?.metrics?.net_pnl_usd);

            return (
              <button
                key={id}
                onClick={() => onSelectRoom(id)}
                className={`pixel-border flex items-center gap-2 border-2 px-3 py-1.5 font-mono text-xs font-bold tracking-tight transition-all ${
                  isSelected
                    ? "border-white/70 bg-slate-800 text-white"
                    : "border-slate-700/80 bg-slate-900/80 text-slate-400 hover:border-slate-500 hover:text-slate-200"
                }`}
                style={
                  isSelected
                    ? { boxShadow: `0 0 14px ${room.accent}44, inset 0 -2px 0 ${room.accent}` }
                    : undefined
                }
              >
                <span
                  className={`h-2.5 w-2.5 ${
                    isPaused
                      ? "bg-rose-500 shadow-[0_0_6px_#f43f5e]"
                      : "animate-pulse bg-emerald-400 shadow-[0_0_8px_#10b981]"
                  }`}
                />
                <span>{room.tabLabel}</span>
                <span
                  className={`px-1.5 py-0.5 text-[10px] ${
                    isPaused
                      ? "bg-rose-500/20 text-rose-300"
                      : "bg-emerald-500/20 text-emerald-300"
                  }`}
                >
                  {status}
                </span>
                <span
                  className={`border px-1.5 py-0.5 text-[10px] font-bold ${getPnlBadgeClass(roomPnl)}`}
                >
                  {formatPnlUsd(roomPnl)}
                </span>
              </button>
            );
          })}

          <div
            className={`pixel-border flex items-center gap-1.5 border-2 px-2.5 py-1.5 font-mono text-xs font-bold ${getPnlBadgeClass(
              globalPnl
            )}`}
            title="Saldo neto acumulado en USD de las 3 salas (BTC + Boom & Crash + Oro)"
          >
            <span className="text-[10px] text-slate-300">NET 3 BOTS</span>
            <span>{formatPnlUsd(globalPnl)}</span>
          </div>
        </div>

        {/* View Framing & Promo Mode Toggle */}
        <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
          {!promoMode ? (
            <div className="flex items-center gap-1 border-2 border-slate-800 bg-slate-900/90 p-1">
              <Monitor className="mx-1 h-3.5 w-3.5 text-slate-400" />
              {Object.values(VIEW_PRESETS).map((preset) => (
                <button
                  key={preset.id}
                  onClick={() => onSelectViewMode(preset.id)}
                  className={`px-2.5 py-1 text-[11px] font-bold transition-colors ${
                    viewMode === preset.id
                      ? "bg-emerald-500 text-slate-950"
                      : "text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  {preset.label}
                </button>
              ))}
            </div>
          ) : (
            <div className="flex items-center gap-1.5 border-2 border-amber-500/70 bg-amber-950/50 px-2.5 py-1 text-[11px] font-bold text-amber-200">
              <Radio className="h-3.5 w-3.5 animate-pulse text-rose-400" />
              <span>LIVE AI QUANT FLOOR</span>
            </div>
          )}

          <button
            onClick={onTogglePromo}
            title="Activa ?promo=1 para grabación limpia en 1080p o formato vertical"
            className={`pixel-border flex items-center gap-1.5 border-2 px-3 py-1.5 text-xs font-bold transition-all ${
              promoMode
                ? "border-amber-400 bg-amber-500 text-slate-950"
                : "border-indigo-500/60 bg-indigo-950/70 text-indigo-200 hover:border-indigo-400"
            }`}
          >
            {promoMode ? <Film className="h-3.5 w-3.5" /> : <Sparkles className="h-3.5 w-3.5" />}
            <span>{promoMode ? "SALIR PROMO" : "MODO PUBLICIDAD (?promo=1)"}</span>
          </button>
        </div>
      </div>
    </header>
  );
}
