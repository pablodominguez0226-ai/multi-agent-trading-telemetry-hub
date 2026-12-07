import type { BotAgent, BotId, BotSnapshot } from '../types';

export type RoomId = BotId | 'bridge';
export type AgentVisualState = 'IDLE' | 'EXECUTING' | 'OFFLINE';

export const WORLD_W = 1260;
export const WORLD_H = 740;

export const PALETTE = {
  exteriorBg: '#0b0e14',
  floorA: '#181b20',
  floorB: '#22262e',
  floorGrid: 'rgba(255, 255, 255, 0.032)',
  wallBase: '#2e3440',
  wallTop: '#3b4252',
  furnitureDark: '#12151c',
  furnitureMid: '#1b202b',
  furnitureLight: '#2d3545',
  accentBlue: '#3b82f6',
  accentGreen: '#10b981',
  accentAmber: '#f59e0b',
  accentRed: '#ef4444',
  accentViolet: '#8b5cf6',
  textPrimary: '#f1f5f9',
  textMuted: '#94a3b8',
};

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export type InteractiveKind =
  | 'screen'
  | 'rack'
  | 'hdmi1'
  | 'conference'
  | 'lounge'
  | 'vault'
  | 'board';

export interface InteractiveObject {
  id: string;
  kind: InteractiveKind;
  botId: RoomId;
  rect: Rect;
  title: string;
  hint: string;
}

export interface RoomConfig {
  id: RoomId;
  title: string;
  subtitle: string;
  accent: string;
  bounds: Rect;
  doorPoint: { x: number; y: number };
  corridorRect: Rect | null;
  desks: Array<{ x: number; y: number }>;
}

export const ROOM_CONFIGS: Record<RoomId, RoomConfig> = {
  oro: {
    id: 'oro',
    title: 'OFICINA ORO',
    subtitle: 'XAUUSD',
    accent: PALETTE.accentAmber,
    bounds: { x: 24, y: 280, w: 320, h: 436 },
    doorPoint: { x: 344, y: 515 },
    corridorRect: { x: 344, y: 470, w: 40, h: 90 },
    desks: [
      { x: 146, y: 436 },
      { x: 256, y: 436 },
      { x: 198, y: 610 },
    ],
  },
  btc: {
    id: 'btc',
    title: 'OFICINA BTC',
    subtitle: 'BTC FUTURES',
    accent: PALETTE.accentBlue,
    bounds: { x: 220, y: 24, w: 820, h: 230 },
    doorPoint: { x: 630, y: 254 },
    corridorRect: { x: 585, y: 254, w: 90, h: 40 },
    desks: [
      { x: 340, y: 194 },
      { x: 485, y: 194 },
      { x: 630, y: 194 },
      { x: 775, y: 194 },
      { x: 920, y: 194 },
    ],
  },
  deriv: {
    id: 'deriv',
    title: 'OFICINA DERIV',
    subtitle: 'BOOM & CRASH',
    accent: PALETTE.accentGreen,
    bounds: { x: 916, y: 280, w: 320, h: 436 },
    doorPoint: { x: 916, y: 515 },
    corridorRect: { x: 876, y: 470, w: 40, h: 90 },
    desks: [
      { x: 1006, y: 436 },
      { x: 1118, y: 436 },
      { x: 1006, y: 610 },
      { x: 1118, y: 610 },
    ],
  },
  bridge: {
    id: 'bridge',
    title: 'SALA CENTRAL',
    subtitle: 'MT5 BRIDGE',
    accent: PALETTE.accentBlue,
    bounds: { x: 384, y: 294, w: 492, h: 422 },
    doorPoint: { x: 630, y: 448 },
    corridorRect: null,
    desks: [],
  },
};

// Lowered 22px (from y=318 to y=340) so SALA CENTRAL · MT5 BRIDGE header is 100% clear
export const BRIDGE_HDMI_SCREEN: Rect = {
  x: 430,
  y: 340,
  w: 400,
  h: 104,
};

export const BRIDGE_TABLE_RECT: Rect = {
  x: 515,
  y: 504,
  w: 230,
  h: 86,
};

// 6 exclusive stopping slots around the conference table (>= 95px separation, strictly outside HDMI1 & table)
export interface BridgeSlot {
  x: number;
  y: number;
  facing: 'left' | 'right';
}

export const BRIDGE_EXCLUSIVE_SLOTS: BridgeSlot[] = [
  { x: 456, y: 492, facing: 'right' }, // 0: Left-upper
  { x: 456, y: 598, facing: 'right' }, // 1: Left-lower (106px from #0)
  { x: 550, y: 662, facing: 'right' }, // 2: Bottom-left (113px from #1)
  { x: 710, y: 662, facing: 'left' },  // 3: Bottom-right (160px from #2)
  { x: 804, y: 598, facing: 'left' },  // 4: Right-lower (113px from #3)
  { x: 804, y: 492, facing: 'left' },  // 5: Right-upper (106px from #4)
];

export const INTERACTIVE_OBJECTS: InteractiveObject[] = [
  // ORO
  {
    id: 'oro_screen',
    kind: 'screen',
    botId: 'oro',
    rect: { x: 76, y: 318, w: 204, h: 38 },
    title: 'Calendario Macro XAUUSD',
    hint: 'Toca para abrir inspector ORO',
  },
  {
    id: 'oro_vault',
    kind: 'vault',
    botId: 'oro',
    rect: { x: 40, y: 368, w: 58, h: 46 },
    title: 'Vault XAU (Lingotes)',
    hint: 'Reserva y PnL realizado de Oro',
  },
  {
    id: 'oro_rack',
    kind: 'rack',
    botId: 'oro',
    rect: { x: 292, y: 368, w: 36, h: 72 },
    title: 'Rack Telemetría gold-bot',
    hint: 'Toca para ver Logs de gold-bot',
  },
  {
    id: 'oro_coffee',
    kind: 'lounge',
    botId: 'oro',
    rect: { x: 40, y: 642, w: 102, h: 58 },
    title: 'Rincón de Café ORO',
    hint: 'Uptime, win rate y riesgo diario',
  },
  // BTC
  {
    id: 'btc_rack_1',
    kind: 'rack',
    botId: 'btc',
    rect: { x: 236, y: 66, w: 34, h: 74 },
    title: 'Rack BTC #1 (btc-trading)',
    hint: 'Toca para ver Logs de btc-trading',
  },
  {
    id: 'btc_rack_2',
    kind: 'rack',
    botId: 'btc',
    rect: { x: 990, y: 66, w: 34, h: 74 },
    title: 'Rack BTC #2 (btc-trading)',
    hint: 'Toca para ver Logs de btc-trading',
  },
  {
    id: 'btc_board',
    kind: 'board',
    botId: 'btc',
    rect: { x: 300, y: 44, w: 140, h: 38 },
    title: 'Pizarra de Estrategia BTC',
    hint: 'Win rate y drawdown de BTC Futures',
  },
  {
    id: 'btc_screen',
    kind: 'screen',
    botId: 'btc',
    rect: { x: 470, y: 42, w: 260, h: 42 },
    title: 'Monitor Orderbook BTC',
    hint: 'Toca para abrir inspector BTC',
  },
  {
    id: 'btc_lounge',
    kind: 'lounge',
    botId: 'btc',
    rect: { x: 760, y: 44, w: 220, h: 74 },
    title: 'Lounge & Sofá BTC',
    hint: 'Uptime y resumen rápido BTC Futures',
  },
  // DERIV
  {
    id: 'deriv_screen',
    kind: 'screen',
    botId: 'deriv',
    rect: { x: 980, y: 318, w: 204, h: 38 },
    title: 'Radar de Spikes Boom/Crash',
    hint: 'Toca para abrir inspector DERIV',
  },
  {
    id: 'deriv_rack',
    kind: 'rack',
    botId: 'deriv',
    rect: { x: 1184, y: 368, w: 36, h: 74 },
    title: 'Rack Telemetría synth-hunter',
    hint: 'Toca para ver Logs de synth-hunter',
  },
  {
    id: 'deriv_water',
    kind: 'lounge',
    botId: 'deriv',
    rect: { x: 1156, y: 636, w: 62, h: 64 },
    title: 'Dispensador DERIV',
    hint: 'Uptime y win rate de Synth Hunter',
  },
  // BRIDGE WAR ROOM
  {
    id: 'bridge_hdmi1',
    kind: 'hdmi1',
    botId: 'bridge',
    rect: BRIDGE_HDMI_SCREEN,
    title: 'Pantalla Central HDMI1 · Orquestador',
    hint: 'Toca para abrir Panel Orquestador y Riesgo',
  },
  {
    id: 'bridge_table',
    kind: 'conference',
    botId: 'bridge',
    rect: BRIDGE_TABLE_RECT,
    title: 'Mesa de Conferencias MT5',
    hint: 'Toca para abrir Cola MT5 y posiciones',
  },
];

export function formatCompactAgentName(displayName: string): string {
  const map: Record<string, string> = {
    'Leonardo (CIO / Lead Quant)': 'CIO · Lead Quant',
    'Agente SMC (Order Blocks & FVG)': 'SMC · Order Blocks',
    'Agente Liquidez / Delta': 'Liquidez · Delta',
    'Agente Ejecución Maker': 'Ejecución Maker',
    'Agente Risk Manager / Circuit Breaker': 'Risk Manager',
  };
  if (map[displayName]) return map[displayName];
  if (displayName.length <= 18) return displayName;
  const idx = displayName.indexOf('(');
  if (idx > 2) return displayName.slice(0, idx).trim();
  return displayName.slice(0, 18).trim();
}

export function resolveAgentVisualState(
  agent: BotAgent,
  bot: BotSnapshot
): AgentVisualState {
  const isBotDown =
    bot.node_state === 'down' ||
    bot.status.active_state !== 'active' ||
    bot.status.killswitch_active;

  const st = (agent.status || '').toUpperCase();
  if (isBotDown || st === 'OFFLINE' || st === 'STOPPED' || st === 'KILLED') {
    return 'OFFLINE';
  }
  if (
    agent.active_signal ||
    st === 'EXECUTING' ||
    st === 'ACTIVE' ||
    st === 'SIGNAL' ||
    st === 'DISPATCHING'
  ) {
    return 'EXECUTING';
  }
  return 'IDLE';
}

export function getRoomAgents(bot: BotSnapshot): BotAgent[] {
  if (bot.agents && bot.agents.length > 0) {
    return bot.agents;
  }
  if (bot.id === 'oro') {
    return [
      {
        agent_id: 'macro',
        desk_id: 0,
        display_name: 'Macro Analyst',
        status: bot.node_state === 'down' ? 'OFFLINE' : 'IDLE',
        dialogue: 'Monitoreando calendario macroeconómico USD.',
        metric: 'Macro Watch',
        badge_color: 'yellow',
        timestamp: bot.updated_at,
      },
      {
        agent_id: 'quant',
        desk_id: 1,
        display_name: 'Gold Quant',
        status: bot.node_state === 'down' ? 'OFFLINE' : 'IDLE',
        dialogue: 'Escaneando estructura XAUUSD 1H/15m.',
        metric: 'XAUUSD',
        badge_color: 'yellow',
        timestamp: bot.updated_at,
      },
      {
        agent_id: 'risk_guard',
        desk_id: 2,
        display_name: 'Risk Guard',
        status: bot.node_state === 'down' ? 'OFFLINE' : 'IDLE',
        dialogue: 'Control de drawdown y exposición activo.',
        metric: 'Risk OK',
        badge_color: 'green',
        timestamp: bot.updated_at,
      },
    ];
  }
  if (bot.id === 'deriv') {
    return [
      {
        agent_id: 'boom',
        desk_id: 0,
        display_name: 'Boom 500/1000',
        status: bot.node_state === 'down' ? 'OFFLINE' : 'IDLE',
        dialogue: 'Escaneando zonas de demanda Boom.',
        metric: 'BOOM',
        badge_color: 'green',
        timestamp: bot.updated_at,
      },
      {
        agent_id: 'crash',
        desk_id: 1,
        display_name: 'Crash 500/1000',
        status: bot.node_state === 'down' ? 'OFFLINE' : 'IDLE',
        dialogue: 'Escaneando zonas de oferta Crash.',
        metric: 'CRASH',
        badge_color: 'green',
        timestamp: bot.updated_at,
      },
      {
        agent_id: 'sniper',
        desk_id: 2,
        display_name: 'Zone Sniper',
        status: bot.node_state === 'down' ? 'OFFLINE' : 'IDLE',
        dialogue: 'Evaluando confluencia de setups pendientes.',
        metric: 'Sniper',
        badge_color: 'yellow',
        timestamp: bot.updated_at,
      },
      {
        agent_id: 'dispatcher',
        desk_id: 3,
        display_name: 'MT5 Dispatcher',
        status: bot.node_state === 'down' ? 'OFFLINE' : 'IDLE',
        dialogue: 'Despacho hacia MT5 Terminal listo.',
        metric: 'MT5 Sync',
        badge_color: 'green',
        timestamp: bot.updated_at,
      },
    ];
  }
  return [];
}

/** Route cleanly between an office desk and the 6 exclusive bridge slots without overlapping HDMI1 or conference table. */
export function buildOfficeWaypoints(
  fromX: number,
  _fromY: number,
  toX: number,
  toY: number,
  botId: BotId,
  goingToBridge: boolean
): Array<{ x: number; y: number }> {
  const door = ROOM_CONFIGS[botId].doorPoint;
  const entryInBridge =
    botId === 'oro'
      ? { x: 416, y: 515 }
      : botId === 'deriv'
      ? { x: 844, y: 515 }
      : { x: 630, y: 450 };

  const corridorExit =
    botId === 'oro'
      ? { x: 314, y: 515 }
      : botId === 'deriv'
      ? { x: 946, y: 515 }
      : { x: 630, y: 230 };

  const pts: Array<{ x: number; y: number }> = [];

  if (goingToBridge) {
    pts.push(corridorExit, door, entryInBridge);
    // Avoid crossing through conference table center (515..745 x 504..590)
    if (botId === 'btc') {
      pts.push({ x: toX < 630 ? 456 : 804, y: 452 });
    } else if (botId === 'oro' && toX > 630) {
      pts.push({ x: 456, y: 638 });
    } else if (botId === 'deriv' && toX < 630) {
      pts.push({ x: 804, y: 638 });
    }
    pts.push({ x: toX, y: toY });
  } else {
    if (botId === 'btc') {
      pts.push({ x: fromX < 630 ? 456 : 804, y: 452 });
    } else if (botId === 'oro' && fromX > 630) {
      pts.push({ x: 456, y: 638 });
    } else if (botId === 'deriv' && fromX < 630) {
      pts.push({ x: 804, y: 638 });
    }
    pts.push(entryInBridge, door, corridorExit, { x: toX, y: toY });
  }

  return pts;
}
