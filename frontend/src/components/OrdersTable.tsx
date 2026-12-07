import { useMemo, useState } from 'react';
import type { BotId, HubSnapshot } from '../types';

interface OrdersTableProps {
  snapshot: HubSnapshot | null;
  selectedBot: BotId | 'all';
}

export function OrdersTable({ snapshot, selectedBot }: OrdersTableProps) {
  const [onlyPlaceLimit, setOnlyPlaceLimit] = useState(false);

  const rows = useMemo(() => {
    if (!snapshot) return [];
    const base =
      selectedBot === 'all'
        ? snapshot.all_orders
        : snapshot.bots[selectedBot]?.mt5_queue.orders ?? [];
    return onlyPlaceLimit
      ? base.filter((o) => o.action === 'PLACE_LIMIT' || o.order_type.includes('LIMIT'))
      : base;
  }, [snapshot, selectedBot, onlyPlaceLimit]);

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between px-3 py-2 border-b border-slate-800">
        <span className="text-[11px] font-mono font-semibold text-slate-300 uppercase tracking-wider">
          Cola MT5 / PLACE_LIMIT ({rows.length})
        </span>
        <label className="flex items-center gap-1.5 text-[11px] font-mono text-slate-400 cursor-pointer select-none">
          <input
            type="checkbox"
            checked={onlyPlaceLimit}
            onChange={(e) => setOnlyPlaceLimit(e.target.checked)}
            className="accent-emerald-500"
          />
          Solo PLACE_LIMIT
        </label>
      </div>

      <div className="flex-1 overflow-auto">
        <table className="w-full text-left font-mono text-[11px]">
          <thead className="sticky top-0 bg-slate-950/95 text-slate-400 border-b border-slate-800">
            <tr>
              <th className="py-1.5 px-2.5">BOT</th>
              <th className="py-1.5 px-2">ACCIÓN</th>
              <th className="py-1.5 px-2">SÍMBOLO</th>
              <th className="py-1.5 px-2">PRECIO</th>
              <th className="py-1.5 px-2">LOTS</th>
              <th className="py-1.5 px-2">ESTADO</th>
              <th className="py-1.5 px-2">LAT</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60">
            {rows.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-6 text-center text-slate-500">
                  Sin órdenes registradas en cola.
                </td>
              </tr>
            ) : (
              rows.slice(0, 40).map((o) => {
                const isErr = o.status.includes('ERROR') || o.status === 'NOT_FOUND';
                const hasTicket = Boolean(o.ticket && o.ticket !== '0');
                const isPlacedWaiting =
                  hasTicket &&
                  (o.status === 'SENT' || o.status === 'PLACED' || o.status === 'PENDING');
                const isQueuedUnprocessed =
                  !hasTicket && (o.status === 'QUEUED' || o.status === 'PENDING');
                return (
                  <tr key={`${o.bot}-${o.id}-${o.created_at}`} className="hover:bg-slate-900/60">
                    <td className="py-1.5 px-2.5 uppercase font-bold text-slate-200">{o.bot}</td>
                    <td className="py-1.5 px-2 text-sky-300">{o.action}</td>
                    <td className="py-1.5 px-2 text-slate-200">
                      {o.symbol}{' '}
                      <span className="text-slate-500">{o.side}</span>
                    </td>
                    <td className="py-1.5 px-2 text-slate-300">
                      {o.entry_price > 0 ? o.entry_price.toFixed(2) : '—'}
                    </td>
                    <td className="py-1.5 px-2 text-slate-300">{o.lots.toFixed(2)}</td>
                    <td className="py-1.5 px-2">
                      <span
                        className={`px-1.5 py-0.5 rounded text-[10px] ${
                          isErr
                            ? 'bg-rose-500/20 text-rose-300'
                            : isQueuedUnprocessed
                            ? 'bg-amber-500/20 text-amber-300'
                            : isPlacedWaiting
                            ? 'bg-sky-500/20 text-sky-300'
                            : 'bg-emerald-500/20 text-emerald-300'
                        }`}
                      >
                        {o.status}{isPlacedWaiting ? ' (LIMIT)' : ''}
                      </span>
                    </td>
                    <td className="py-1.5 px-2 text-slate-400">
                      {o.latency_ms != null ? `${o.latency_ms}ms` : '—'}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
