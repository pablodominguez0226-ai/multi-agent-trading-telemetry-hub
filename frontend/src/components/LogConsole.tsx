import { useMemo, useState } from 'react';
import type { BotId, HubSnapshot } from '../types';

interface LogConsoleProps {
  snapshot: HubSnapshot | null;
  selectedBot: BotId | 'all';
}

export function LogConsole({ snapshot, selectedBot }: LogConsoleProps) {
  const [levelFilter, setLevelFilter] = useState<'ALL' | 'ERROR' | 'WARN' | 'INFO'>('ALL');
  const [search, setSearch] = useState('');

  const logs = useMemo(() => {
    if (!snapshot) return [];
    const base =
      selectedBot === 'all' ? snapshot.all_logs : snapshot.bots[selectedBot]?.logs ?? [];
    return base.filter((entry) => {
      if (levelFilter !== 'ALL' && entry.level !== levelFilter) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return (
          entry.message.toLowerCase().includes(q) ||
          entry.bot.toLowerCase().includes(q) ||
          entry.source.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [snapshot, selectedBot, levelFilter, search]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 border-b border-slate-800">
        <div className="flex items-center gap-1">
          {(['ALL', 'ERROR', 'WARN', 'INFO'] as const).map((lvl) => (
            <button
              key={lvl}
              type="button"
              onClick={() => setLevelFilter(lvl)}
              className={`px-2 py-0.5 rounded text-[10px] font-mono transition ${
                levelFilter === lvl
                  ? 'bg-slate-700 text-white font-semibold'
                  : 'text-slate-400 hover:text-white'
              }`}
            >
              {lvl}
            </button>
          ))}
        </div>
        <input
          type="text"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filtrar logs..."
          className="bg-slate-900 border border-slate-700 rounded px-2 py-0.5 text-[11px] font-mono text-slate-200 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500 w-36"
        />
      </div>

      <div className="flex-1 overflow-auto p-2 space-y-1 font-mono text-[11px]">
        {logs.length === 0 ? (
          <div className="py-6 text-center text-slate-500">Sin logs para el filtro actual.</div>
        ) : (
          logs.slice(0, 60).map((lg, idx) => (
            <div
              key={`${lg.bot}-${idx}-${lg.timestamp}`}
              className="flex items-start gap-2 px-2 py-1 rounded bg-slate-900/50 border border-slate-800/60"
            >
              <span className="uppercase text-[10px] font-bold text-slate-400 w-10 shrink-0">
                {lg.bot}
              </span>
              <span
                className={`text-[10px] font-bold w-11 shrink-0 ${
                  lg.level === 'ERROR'
                    ? 'text-rose-400'
                    : lg.level === 'WARN'
                    ? 'text-amber-400'
                    : 'text-emerald-400'
                }`}
              >
                {lg.level}
              </span>
              <span className="text-slate-300 break-all leading-snug">{lg.message}</span>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
