import { Eye, EyeOff, KeyRound, Radio, X } from 'lucide-react';
import { useState } from 'react';
import type { WsStatus } from '../hooks/useTelemetry';
import { STATE_COLORS, type BotId, type HubSnapshot } from '../types';

interface TopBarProps {
  snapshot: HubSnapshot | null;
  wsStatus: WsStatus;
  selectedBot: BotId | 'all';
  onSelectBot: (target: BotId | 'all') => void;
  apiToken: string;
  onChangeApiToken: (token: string) => void;
}

export function TopBar({
  snapshot,
  wsStatus,
  selectedBot,
  onSelectBot,
  apiToken,
  onChangeApiToken,
}: TopBarProps) {
  const [tokenOpen, setTokenOpen] = useState(false);
  const [showToken, setShowToken] = useState(false);
  const c = snapshot?.consolidated;
  const netPnl = c?.net_pnl_usd ?? 0;
  const dailyPnl = c?.daily_pnl_usd ?? 0;

  return (
    <header className="pointer-events-none fixed top-3 left-3 right-3 z-30 pt-[env(safe-area-inset-top)] flex flex-wrap items-center justify-between gap-2 max-w-full">
      {/* Left Pill: Quick Office Selector + WS Live (horizontally scrollable on narrow mobile) */}
      <div className="pointer-events-auto flex items-center gap-1 bg-[#12151b]/90 border border-slate-800/95 rounded-full px-1.5 py-1 backdrop-blur-md shadow-lg max-w-full overflow-x-auto">
        <button
          type="button"
          onClick={() => onSelectBot('all')}
          className={`shrink-0 px-2.5 py-1 rounded-full text-[11px] font-mono transition ${
            selectedBot === 'all'
              ? 'bg-slate-700 text-white font-semibold'
              : 'text-slate-400 hover:text-white'
          }`}
        >
          GLOBAL
        </button>
        {(['oro', 'btc', 'deriv'] as BotId[]).map((id) => {
          const b = snapshot?.bots?.[id];
          const color = b ? STATE_COLORS[b.node_state] : '#64748b';
          return (
            <button
              key={id}
              type="button"
              onClick={() => onSelectBot(id)}
              className={`shrink-0 flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-mono uppercase transition ${
                selectedBot === id
                  ? 'bg-slate-700 text-white font-semibold'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              <span className="w-2 h-2 rounded-full" style={{ backgroundColor: color }} />
              {id}
            </button>
          );
        })}

        <span
          className={`shrink-0 inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono border ml-0.5 ${
            wsStatus === 'connected'
              ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
              : 'bg-amber-500/10 text-amber-300 border-amber-500/30'
          }`}
          title={wsStatus === 'connected' ? 'WebSocket conectado' : 'Reconectando'}
        >
          <Radio className="w-2.5 h-2.5 animate-pulse" />
          WS
        </span>
      </div>

      {/* Right Pill: NET PNL / DAILY PNL + Key Icon for HUB_API_TOKEN */}
      <div className="pointer-events-auto relative flex items-center gap-2.5 bg-[#12151b]/90 border border-slate-800/95 rounded-full px-3 py-1 backdrop-blur-md shadow-lg font-mono text-[11px] ml-auto">
        <div className="flex items-center gap-1">
          <span className="text-[9px] text-slate-400 uppercase">NET</span>
          <span className={`font-bold ${netPnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
            {netPnl >= 0 ? '+' : ''}${netPnl.toFixed(2)}
          </span>
        </div>

        <div className="w-px h-3.5 bg-slate-800" />

        <div className="flex items-center gap-1">
          <span className="text-[9px] text-slate-400 uppercase">DAY</span>
          <span className={`font-bold ${dailyPnl >= 0 ? 'text-emerald-400' : 'text-rose-400'}`}>
            {dailyPnl >= 0 ? '+' : ''}${dailyPnl.toFixed(2)}
          </span>
        </div>

        <button
          type="button"
          onClick={() => setTokenOpen((o) => !o)}
          className={`relative p-1.5 rounded-full border transition ${
            apiToken.trim()
              ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
              : 'bg-slate-900 border-slate-700 text-amber-400 hover:text-amber-300'
          }`}
          title="Configurar HUB_API_TOKEN"
          aria-label="Configurar HUB_API_TOKEN"
        >
          <KeyRound className="w-3.5 h-3.5" />
        </button>

        {/* Compact Popover for HUB_API_TOKEN */}
        {tokenOpen && (
          <div className="absolute right-0 top-11 z-40 w-64 rounded-lg border border-slate-700 bg-[#14171d]/95 p-2.5 shadow-2xl backdrop-blur-md">
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-[10px] text-slate-300 uppercase tracking-wider">
                HUB_API_TOKEN
              </span>
              <button
                type="button"
                onClick={() => setTokenOpen(false)}
                className="text-slate-400 hover:text-white"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
            <div className="flex items-center gap-1.5 bg-[#0f1115] border border-slate-700 rounded px-2 py-1">
              <input
                type={showToken ? 'text' : 'password'}
                value={apiToken}
                onChange={(e) => onChangeApiToken(e.target.value)}
                placeholder="Pega tu token..."
                aria-label="HUB_API_TOKEN"
                className="bg-transparent text-xs font-mono text-slate-100 placeholder:text-slate-500 focus:outline-none w-full"
              />
              <button
                type="button"
                onClick={() => setShowToken((s) => !s)}
                className="text-slate-400 hover:text-slate-200 shrink-0"
                title={showToken ? 'Ocultar token' : 'Mostrar token'}
              >
                {showToken ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
              </button>
            </div>
          </div>
        )}
      </div>
    </header>
  );
}
