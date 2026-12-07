import { useMemo } from 'react';
import type { ChatFeedItem } from '../office/VirtualOfficeCanvas';
import type { BotId } from '../types';

interface ChatFeedProps {
  items: ChatFeedItem[];
  selectedBot: BotId | 'all';
}

export function ChatFeed({ items, selectedBot }: ChatFeedProps) {
  const filtered = useMemo(() => {
    if (selectedBot === 'all') return items;
    return items.filter((item) => item.bot === selectedBot);
  }, [items, selectedBot]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-3 py-2 border-b border-slate-800">
        <span className="text-[11px] font-mono font-semibold text-slate-300 uppercase tracking-wider">
          Chat de Oficina estilo ZEP ({filtered.length})
        </span>
        <span className="text-[10px] font-mono text-slate-500">
          telemetry_state · señales · MT5
        </span>
      </div>

      <div className="flex-1 overflow-auto p-2 space-y-1.5 font-mono text-[11px]">
        {filtered.length === 0 ? (
          <div className="py-6 text-center text-slate-500">
            Esperando diálogos y señales en vivo...
          </div>
        ) : (
          filtered.map((item) => (
            <div
              key={item.id}
              className="flex items-start gap-2 px-2.5 py-1.5 rounded bg-[#14171d] border border-slate-800/80"
            >
              <span className="text-[10px] text-slate-500 shrink-0 mt-0.5">
                {item.time}
              </span>
              <span
                className="text-[9px] px-1.5 py-0.2 rounded uppercase font-semibold shrink-0 mt-0.5"
                style={{
                  backgroundColor: `${item.accent}20`,
                  color: item.accent,
                  border: `1px solid ${item.accent}45`,
                }}
              >
                {item.tag}
              </span>
              <div className="min-w-0 leading-snug break-words">
                <span className="font-bold" style={{ color: item.accent }}>
                  {item.agentName}:
                </span>{' '}
                <span className="text-slate-200">{item.text}</span>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
