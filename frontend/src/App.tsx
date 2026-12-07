import { Activity, Layers, MessageSquare, Shield, Terminal, X } from 'lucide-react';
import { useCallback, useState } from 'react';
import { BotInspector } from './components/BotInspector';
import { ChatFeed } from './components/ChatFeed';
import { LogConsole } from './components/LogConsole';
import { OrchestratorPanel } from './components/OrchestratorPanel';
import { OrdersTable } from './components/OrdersTable';
import { TopBar } from './components/TopBar';
import { useTelemetry } from './hooks/useTelemetry';
import {
  type ChatFeedItem,
  type DrawerMode,
  VirtualOfficeCanvas,
} from './office/VirtualOfficeCanvas';
import type { BotId } from './types';

export default function App() {
  const { snapshot, wsStatus, apiToken, setApiToken, sendControlAction, sendOrchestratorCommand } = useTelemetry();
  const [selectedBot, setSelectedBot] = useState<BotId | 'all'>('all');
  const [selectedAgentId, setSelectedAgentId] = useState<string | null>(null);
  const [activeDrawer, setActiveDrawer] = useState<DrawerMode>('none');
  const [chatItems, setChatItems] = useState<ChatFeedItem[]>([]);

  const handleEmitChat = useCallback((entry: ChatFeedItem) => {
    setChatItems((prev) => [entry, ...prev].slice(0, 80));
  }, []);

  const handleSelectBot = useCallback((target: BotId | 'all') => {
    setSelectedBot(target);
    setSelectedAgentId(null);
    if (target === 'all') {
      setActiveDrawer('none');
    } else {
      setActiveDrawer('summary');
    }
  }, []);

  const handleSelectAgent = useCallback((botId: BotId, agentId: string | null) => {
    setSelectedBot(botId);
    setSelectedAgentId(agentId);
    setActiveDrawer('summary');
  }, []);

  const handleOpenLogsForBot = useCallback((botId: BotId) => {
    setSelectedBot(botId);
    setSelectedAgentId(null);
    setActiveDrawer('logs');
  }, []);

  const handleOpenMt5Queue = useCallback(() => {
    setSelectedBot('all');
    setSelectedAgentId(null);
    setActiveDrawer('orders');
  }, []);

  const handleOpenOrchestrator = useCallback(() => {
    setSelectedBot('all');
    setSelectedAgentId(null);
    setActiveDrawer('orchestrator');
  }, []);

  const toggleDrawer = (mode: Exclude<DrawerMode, 'none'>) => {
    setActiveDrawer((prev) => (prev === mode ? 'none' : mode));
  };

  const pendingQueue = snapshot?.consolidated?.pending_mt5_orders ?? 0;
  const anomalyCount = snapshot?.orchestrator?.active_anomalies?.length ?? 0;

  return (
    <div className="relative w-screen h-[100dvh] overflow-hidden bg-[#0b0e14] select-none">
      {/* 100% Full-Viewport Interactive ZEP Office Canvas */}
      <div className="absolute inset-0">
        <VirtualOfficeCanvas
          snapshot={snapshot}
          selectedBot={selectedBot}
          selectedAgentId={selectedAgentId}
          activeDrawer={activeDrawer}
          onSelectBot={handleSelectBot}
          onSelectAgent={handleSelectAgent}
          onOpenLogsForBot={handleOpenLogsForBot}
          onOpenMt5Queue={handleOpenMt5Queue}
          onOpenOrchestrator={handleOpenOrchestrator}
          onEmitChat={handleEmitChat}
        />
      </div>

      {/* Translucent Floating HUD Overlay */}
      <TopBar
        snapshot={snapshot}
        wsStatus={wsStatus}
        selectedBot={selectedBot}
        onSelectBot={handleSelectBot}
        apiToken={apiToken}
        onChangeApiToken={setApiToken}
      />

      <div className="relative z-10 pointer-events-none flex flex-col justify-end w-full h-full pt-16">

        {/* Desktop Drawers & Mobile 55dvh Bottom Sheet */}
        {activeDrawer !== 'none' && (
          <div className="fixed inset-x-0 bottom-0 z-30 h-[55dvh] md:static md:z-auto md:h-auto md:flex-1 md:min-h-0 flex items-end md:items-stretch justify-end p-0 md:p-3 pointer-events-none">
            {activeDrawer === 'summary' ? (
              <div className="pointer-events-auto w-full h-full md:w-[400px] md:ml-auto flex flex-col bg-[#12151b]/96 md:bg-transparent rounded-t-2xl md:rounded-lg shadow-2xl border-t md:border-t-0 border-slate-700 overflow-hidden">
                <div className="md:hidden flex justify-center py-1.5 bg-[#181b20] border-b border-slate-800 shrink-0">
                  <div className="w-10 h-1 rounded-full bg-slate-600" />
                </div>
                <div className="flex-1 min-h-0">
                  <BotInspector
                    snapshot={snapshot}
                    selectedBot={selectedBot}
                    selectedAgentId={selectedAgentId}
                    onSelectBot={handleSelectBot}
                    onSelectAgent={setSelectedAgentId}
                    onClose={() => setActiveDrawer('none')}
                    onControl={async (bot, action) => {
                      await sendControlAction(bot, action);
                    }}
                  />
                </div>
              </div>
            ) : (
              <section className="pointer-events-auto w-full h-full md:h-80 md:w-[640px] md:self-end md:mr-auto bg-[#12151b]/96 border-t md:border border-slate-700/90 rounded-t-2xl md:rounded-lg backdrop-blur-md shadow-2xl flex flex-col overflow-hidden">
                <div className="md:hidden flex justify-center pt-1.5 pb-1 bg-[#181b20] shrink-0">
                  <div className="w-10 h-1 rounded-full bg-slate-600" />
                </div>
                <div className="flex items-center justify-between border-b border-slate-800 bg-[#181b20]/95 px-3 py-1.5 shrink-0">
                  <div className="flex items-center gap-1 overflow-x-auto">
                    {(['orchestrator', 'orders', 'chat', 'logs'] as const).map((tab) => (
                      <button
                        key={tab}
                        type="button"
                        onClick={() => setActiveDrawer(tab)}
                        className={`shrink-0 px-2.5 py-1 rounded text-[11px] font-mono transition ${
                          activeDrawer === tab
                            ? 'bg-[#12151b] text-white border border-slate-700 font-semibold'
                            : 'text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        {tab === 'orchestrator'
                          ? `Orquestador${anomalyCount > 0 ? ` (${anomalyCount})` : ''}`
                          : tab === 'orders'
                          ? 'Cola MT5'
                          : tab === 'chat'
                          ? `Chat (${chatItems.length})`
                          : 'Logs'}
                      </button>
                    ))}
                  </div>
                  <button
                    type="button"
                    onClick={() => setActiveDrawer('none')}
                    className="p-1 rounded text-slate-400 hover:text-white hover:bg-slate-800 transition"
                    aria-label="Cerrar panel"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                <div className="flex-1 min-h-0">
                  {activeDrawer === 'orchestrator' ? (
                    <OrchestratorPanel snapshot={snapshot} onCommand={sendOrchestratorCommand} />
                  ) : activeDrawer === 'orders' ? (
                    <OrdersTable snapshot={snapshot} selectedBot={selectedBot} />
                  ) : activeDrawer === 'chat' ? (
                    <ChatFeed items={chatItems} selectedBot={selectedBot} />
                  ) : (
                    <LogConsole snapshot={snapshot} selectedBot={selectedBot} />
                  )}
                </div>
              </section>
            )}
          </div>
        )}

        {/* Minimalist Bottom Dock of Floating Pills */}
        <div className="pointer-events-none flex justify-center pb-2.5 px-2">
          <nav className="pointer-events-auto flex items-center gap-1 sm:gap-1.5 bg-[#12151b]/90 border border-slate-800/95 rounded-full px-2 py-1 backdrop-blur-md shadow-xl font-mono text-[11px] overflow-x-auto max-w-full">
            <button
              type="button"
              onClick={() => toggleDrawer('orchestrator')}
              className={`shrink-0 flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-full transition ${
                activeDrawer === 'orchestrator'
                  ? 'bg-rose-500/20 text-rose-300 border border-rose-500/40 font-semibold'
                  : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
              }`}
            >
              <Shield className="w-3.5 h-3.5 text-rose-400" />
              <span>Orquestador</span>
              {anomalyCount > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-rose-500/30 text-rose-200 text-[9px]">
                  {anomalyCount}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => toggleDrawer('orders')}
              className={`flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-full transition ${
                activeDrawer === 'orders'
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 font-semibold'
                  : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
              }`}
            >
              <Activity className="w-3.5 h-3.5 text-emerald-400" />
              <span>Cola MT5</span>
              {pendingQueue > 0 && (
                <span className="px-1.5 py-0.2 rounded-full bg-amber-500/25 text-amber-300 text-[9px]">
                  {pendingQueue}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => toggleDrawer('chat')}
              className={`flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-full transition ${
                activeDrawer === 'chat'
                  ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40 font-semibold'
                  : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
              }`}
            >
              <MessageSquare className="w-3.5 h-3.5 text-amber-400" />
              <span>Chat</span>
            </button>

            <button
              type="button"
              onClick={() => toggleDrawer('logs')}
              className={`flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-full transition ${
                activeDrawer === 'logs'
                  ? 'bg-sky-500/20 text-sky-300 border border-sky-500/40 font-semibold'
                  : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
              }`}
            >
              <Terminal className="w-3.5 h-3.5 text-sky-400" />
              <span>Logs</span>
            </button>

            <button
              type="button"
              onClick={() => toggleDrawer('summary')}
              className={`flex items-center gap-1.5 px-2.5 sm:px-3 py-1.5 rounded-full transition ${
                activeDrawer === 'summary'
                  ? 'bg-blue-500/20 text-blue-300 border border-blue-500/40 font-semibold'
                  : 'text-slate-300 hover:text-white hover:bg-slate-800/70'
              }`}
            >
              <Layers className="w-3.5 h-3.5 text-blue-400" />
              <span>Resumen</span>
            </button>
          </nav>
        </div>
      </div>
    </div>
  );
}
