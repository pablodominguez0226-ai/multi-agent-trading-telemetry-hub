import type { BotId, BotSnapshot, HubSnapshot } from '../types';
import {
  BRIDGE_HDMI_SCREEN,
  BRIDGE_TABLE_RECT,
  INTERACTIVE_OBJECTS,
  PALETTE,
  ROOM_CONFIGS,
  WORLD_H,
  WORLD_W,
  formatCompactAgentName,
  type InteractiveObject,
  type Rect,
  type RoomConfig,
  type RoomId,
} from './layout';

export interface SignalPulse {
  x: number;
  y: number;
  targetX: number;
  targetY: number;
  progress: number;
  color: string;
}

export interface ScreenSpeechBubble {
  anchorX: number;
  headY: number;
  footY: number;
  w: number;
  h: number;
  x: number;
  y: number;
  tailX: number;
  tailDir: 'down' | 'up';
  speaker: string;
  lines: string[];
  accent: string;
}

export function drawRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  color: string
) {
  ctx.fillStyle = color;
  ctx.fillRect(Math.round(x), Math.round(y), Math.round(w), Math.round(h));
}

function drawRoundedPanel(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number,
  fill: string,
  stroke?: string,
  lineWidth = 1.5
) {
  ctx.beginPath();
  ctx.roundRect(x, y, w, h, r);
  ctx.fillStyle = fill;
  ctx.fill();
  if (stroke) {
    ctx.strokeStyle = stroke;
    ctx.lineWidth = lineWidth;
    ctx.stroke();
  }
}

function drawTiledFloor(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  tileSize = 28
) {
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();

  for (let ty = y; ty < y + h; ty += tileSize) {
    const row = Math.floor((ty - y) / tileSize);
    for (let tx = x; tx < x + w; tx += tileSize) {
      const col = Math.floor((tx - x) / tileSize);
      const isAlt = (row + col) % 2 === 0;
      drawRect(ctx, tx, ty, tileSize, tileSize, isAlt ? PALETTE.floorA : PALETTE.floorB);
      drawRect(ctx, tx, ty, tileSize, 1, PALETTE.floorGrid);
      drawRect(ctx, tx, ty, 1, tileSize, PALETTE.floorGrid);
    }
  }
  ctx.restore();
}

function drawRoomShell(
  ctx: CanvasRenderingContext2D,
  room: RoomConfig,
  isSelected: boolean,
  isHovered: boolean,
  isOffline: boolean
) {
  const { x, y, w, h } = room.bounds;
  const wallT = 10;

  drawRect(ctx, x + 4, y + 6, w, h, 'rgba(0, 0, 0, 0.45)');
  drawTiledFloor(ctx, x, y, w, h, 28);

  // Header strip strictly above wall furnishings
  drawRect(ctx, x, y, w, 28, PALETTE.furnitureDark);
  drawRect(ctx, x, y + 28, w, 2, isOffline ? PALETTE.accentRed : room.accent);

  const wallColor = isSelected ? '#3b4252' : isHovered ? '#333947' : PALETTE.wallBase;
  drawRect(ctx, x, y, w, wallT, wallColor);

  if (room.id === 'btc') {
    const gapStart = room.doorPoint.x - 45;
    const gapEnd = room.doorPoint.x + 45;
    drawRect(ctx, x, y + h - wallT, gapStart - x, wallT, wallColor);
    drawRect(ctx, gapEnd, y + h - wallT, x + w - gapEnd, wallT, wallColor);
  } else {
    drawRect(ctx, x, y + h - wallT, w, wallT, wallColor);
  }

  if (room.id === 'bridge' || room.id === 'deriv') {
    const gapTop = 470;
    const gapBot = 560;
    drawRect(ctx, x, y, wallT, gapTop - y, wallColor);
    drawRect(ctx, x, gapBot, wallT, y + h - gapBot, wallColor);
  } else {
    drawRect(ctx, x, y, wallT, h, wallColor);
  }

  if (room.id === 'oro' || room.id === 'bridge') {
    const gapTop = 470;
    const gapBot = 560;
    drawRect(ctx, x + w - wallT, y, wallT, gapTop - y, wallColor);
    drawRect(ctx, x + w - wallT, gapBot, wallT, y + h - gapBot, wallColor);
  } else {
    drawRect(ctx, x + w - wallT, y, wallT, h, wallColor);
  }

  if (isSelected || isHovered) {
    ctx.strokeStyle = isSelected ? room.accent : 'rgba(226, 232, 240, 0.45)';
    ctx.lineWidth = isSelected ? 2 : 1.5;
    ctx.strokeRect(x + 1, y + 1, w - 2, h - 2);
  }

  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.font = 'bold 10px "JetBrains Mono", monospace';
  ctx.fillStyle = isOffline ? '#fca5a5' : PALETTE.textPrimary;
  ctx.fillText(room.title, x + 15, y + 18);

  ctx.font = '600 9px "JetBrains Mono", monospace';
  ctx.fillStyle = isOffline ? PALETTE.accentRed : room.accent;
  const titleW = ctx.measureText(room.title).width;
  ctx.fillText(`· ${isOffline ? 'OFFLINE' : room.subtitle}`, x + 22 + titleW, y + 18);
}

function drawCorridor(
  ctx: CanvasRenderingContext2D,
  room: RoomConfig,
  isOffline: boolean,
  anyExecuting: boolean,
  tick: number
) {
  if (!room.corridorRect) return;
  const { x, y, w, h } = room.corridorRect;
  drawTiledFloor(ctx, x, y, w, h, 28);

  const isVertical = room.id === 'btc';
  const railColor = isOffline ? '#451a1a' : anyExecuting ? room.accent : PALETTE.furnitureLight;

  if (isVertical) {
    drawRect(ctx, x, y, 7, h, PALETTE.wallBase);
    drawRect(ctx, x + w - 7, y, 7, h, PALETTE.wallBase);
    drawRect(ctx, x + 7, y, 2, h, railColor);
    drawRect(ctx, x + w - 9, y, 2, h, railColor);
    if (!isOffline) {
      const py = y + ((tick * 1.1) % Math.max(8, h - 8));
      drawRect(ctx, x + w / 2 - 3, py, 5, 5, anyExecuting ? room.accent : 'rgba(148,163,184,0.4)');
    }
  } else {
    drawRect(ctx, x, y, w, 7, PALETTE.wallBase);
    drawRect(ctx, x, y + h - 7, w, 7, PALETTE.wallBase);
    drawRect(ctx, x, y + 7, w, 2, railColor);
    drawRect(ctx, x, y + h - 9, w, 2, railColor);
    if (!isOffline) {
      const dir = room.id === 'oro' ? 1 : -1;
      const offset = (tick * 1.1) % Math.max(8, w - 8);
      const px = dir > 0 ? x + offset : x + w - 5 - offset;
      drawRect(ctx, px, y + h / 2 - 2.5, 5, 5, anyExecuting ? room.accent : 'rgba(148,163,184,0.4)');
    }
  }
}

/** LAYER 1: Exterior backdrop, tiled floors, corridors and walls */
export function drawFloorAndWallsLayer(
  ctx: CanvasRenderingContext2D,
  snapshot: HubSnapshot | null,
  selectedRoom: RoomId | 'all',
  hoveredRoom: RoomId | null,
  tick: number
) {
  drawRect(ctx, 0, 0, WORLD_W, WORLD_H, PALETTE.exteriorBg);

  ctx.fillStyle = 'rgba(255, 255, 255, 0.015)';
  for (let gx = 0; gx < WORLD_W; gx += 36) {
    ctx.fillRect(gx, 0, 1, WORLD_H);
  }
  for (let gy = 0; gy < WORLD_H; gy += 36) {
    ctx.fillRect(0, gy, WORLD_W, 1);
  }

  const bots = snapshot?.bots;
  const isOffline = (id: RoomId): boolean => {
    if (id === 'bridge') {
      return snapshot?.consolidated?.bridge_status === 'offline';
    }
    const b: BotSnapshot | undefined = bots?.[id];
    if (!b) return false;
    return (
      b.node_state === 'down' ||
      b.status.active_state !== 'active' ||
      b.status.killswitch_active
    );
  };

  (['oro', 'btc', 'deriv'] as const).forEach((id) => {
    const b = bots?.[id];
    const hasExec = Boolean(
      b &&
        !isOffline(id) &&
        ((b.agents || []).some((ag) => (ag.status || '').toUpperCase() === 'EXECUTING') ||
          (b.mt5_queue.pending_queue_count ?? b.mt5_queue.queued_count ?? 0) > 0)
    );
    drawCorridor(ctx, ROOM_CONFIGS[id], isOffline(id), hasExec, tick);
  });

  (['oro', 'btc', 'deriv', 'bridge'] as RoomId[]).forEach((id) => {
    drawRoomShell(
      ctx,
      ROOM_CONFIGS[id],
      selectedRoom === id,
      hoveredRoom === id,
      isOffline(id)
    );
  });
}

export function drawWorkstationDesk(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  accent: string,
  isOffline: boolean,
  tick: number,
  seed: number,
  chartType: 'gold' | 'btc' | 'deriv'
) {
  const dw = 78;
  const dh = 26;
  const dx = Math.round(x - dw / 2);
  const dy = Math.round(y - 44);

  // Chair tucked behind desk with distinct backrest + seat cushion
  drawRoundedPanel(ctx, x - 12, y - 16, 24, 15, 4, PALETTE.furnitureMid, PALETTE.furnitureLight, 1.2);
  drawRect(ctx, x - 9, y - 14, 18, 4, PALETTE.furnitureLight);

  drawRect(ctx, dx + 3, dy + dh, dw - 3, 4, 'rgba(0, 0, 0, 0.45)');
  drawRect(ctx, dx, dy, dw, dh, PALETTE.furnitureMid);
  drawRect(ctx, dx, dy, dw, 15, PALETTE.furnitureLight);
  drawRect(ctx, dx, dy + 14, dw, 2, isOffline ? '#451a1a' : accent);

  // Dual monitors with crisp mini-candles / trend graphs
  for (let m = 0; m < 2; m++) {
    const mx = dx + 6 + m * 34;
    const my = dy - 13;
    drawRoundedPanel(ctx, mx, my, 32, 19, 2, PALETTE.furnitureDark, '#3b4252', 1);
    drawRect(ctx, mx + 2, my + 2, 28, 15, isOffline ? '#1f1215' : '#0b0f16');
    drawRect(ctx, mx + 13, my + 19, 6, 3, '#3b4252');

    if (!isOffline) {
      // Subtle horizontal grid line inside monitor
      drawRect(ctx, mx + 3, my + 9, 26, 1, 'rgba(148,163,184,0.12)');
      for (let b = 0; b < 5; b++) {
        const bh =
          chartType === 'deriv'
            ? (b + (tick >> 4) + seed) % 4 === 0
              ? 11
              : 4
            : 3 + (((tick >> 4) + b * 3 + m * 4 + seed) % 9);
        const col =
          chartType === 'gold'
            ? (b + m) % 3 === 0
              ? PALETTE.accentGreen
              : PALETTE.accentAmber
            : chartType === 'btc'
            ? (b + m) % 2 === 0
              ? PALETTE.accentBlue
              : PALETTE.accentAmber
            : b % 2 === 0
            ? PALETTE.accentGreen
            : PALETTE.accentViolet;
        const bx = mx + 4 + b * 5;
        // Candlestick wick + body
        drawRect(ctx, bx + 1, my + 14 - bh - 2, 1, bh + 3, col);
        drawRect(ctx, bx, my + 15 - bh, 3, Math.max(3, bh - 1), col);
      }
    } else {
      drawRect(ctx, mx + 5, my + 8, 22, 2, '#7f1d1d');
    }
  }

  drawRect(ctx, dx + 24, dy + 7, 26, 4, PALETTE.furnitureDark);
  drawRect(ctx, dx + 60, dy + 5, 5, 5, '#cbd5e1');
}

function drawServerRack(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  tick: number,
  isOffline: boolean,
  accentA: string,
  accentB: string
) {
  drawRoundedPanel(ctx, x, y, w, h, 3, PALETTE.furnitureDark, PALETTE.furnitureLight, 1.2);
  drawRect(ctx, x + 3, y + 3, w - 6, h - 6, PALETTE.furnitureMid);
  const rows = Math.floor((h - 8) / 13);
  for (let row = 0; row < rows; row++) {
    const sy = y + 6 + row * 13;
    drawRect(ctx, x + 5, sy, w - 10, 9, '#0f1218');
    const blinkA = !isOffline && ((tick >> 3) + row) % 3 !== 0;
    const blinkB = !isOffline && ((tick >> 4) + row * 2) % 2 === 0;
    drawRect(ctx, x + 7, sy + 3, 3, 3, isOffline ? '#7f1d1d' : blinkA ? accentA : '#334155');
    drawRect(ctx, x + 13, sy + 3, 3, 3, isOffline ? '#7f1d1d' : blinkB ? accentB : '#334155');
    drawRect(ctx, x + 19, sy + 3, Math.max(4, w - 25), 2, PALETTE.furnitureLight);
  }
}

function drawPlant(ctx: CanvasRenderingContext2D, x: number, y: number) {
  drawRect(ctx, x - 8, y + 2, 16, 11, PALETTE.furnitureDark);
  drawRect(ctx, x - 6, y + 4, 12, 7, PALETTE.furnitureLight);
  drawRect(ctx, x - 7, y - 8, 5, 10, '#059669');
  drawRect(ctx, x + 2, y - 6, 5, 8, '#047857');
  drawRect(ctx, x - 3, y - 12, 7, 11, '#10b981');
  drawRect(ctx, x - 1, y - 10, 3, 4, '#34d399');
}

function drawOroFurniture(
  ctx: CanvasRenderingContext2D,
  bot: BotSnapshot | undefined,
  tick: number,
  isOffline: boolean
) {
  // 1. Wall Macro Calendar Screen
  drawRoundedPanel(ctx, 76, 318, 204, 38, 4, PALETTE.furnitureDark, PALETTE.accentAmber, 1.5);
  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.font = 'bold 8.5px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.accentAmber;
  ctx.fillText('CALENDARIO MACRO XAUUSD', 84, 330);
  ctx.font = '500 8.5px "JetBrains Mono", monospace';
  const macroAg = bot?.agents?.find((a) => a.agent_id === 'macro');
  const macroTxt = macroAg?.metric || 'Calendario USD Activo';
  ctx.fillStyle = isOffline ? '#fca5a5' : '#e2e8f0';
  ctx.fillText(macroTxt.slice(0, 26), 84, 344);

  // 2. Vault XAU with gleaming gold bullion bars & glass reflection
  drawRoundedPanel(ctx, 40, 368, 58, 46, 4, PALETTE.furnitureDark, PALETTE.furnitureLight, 1.5);
  drawRect(ctx, 44, 373, 50, 29, '#171b24');
  for (let row = 0; row < 2; row++) {
    for (let col = 0; col < 3; col++) {
      const gx = 48 + col * 15;
      const gy = 391 - row * 9;
      drawRect(ctx, gx, gy, 12, 7, isOffline ? '#78350f' : '#d97706');
      drawRect(ctx, gx + 1, gy + 1, 10, 4, isOffline ? '#92400e' : '#fbbf24');
      drawRect(ctx, gx + 2, gy + 1, 6, 2, isOffline ? '#b45309' : '#fef08a');
    }
  }
  // Diagonal glass shine
  drawRect(ctx, 46, 375, 10, 2, 'rgba(255,255,255,0.22)');
  ctx.font = 'bold 6.5px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.accentAmber;
  ctx.fillText('VAULT XAU', 49, 408);

  // 3. Telemetry Rack
  drawServerRack(ctx, 292, 368, 36, 72, tick, isOffline, PALETTE.accentAmber, PALETTE.accentGreen);

  // 4. Bookshelf
  drawRoundedPanel(ctx, 40, 552, 42, 74, 3, PALETTE.furnitureDark, PALETTE.furnitureLight, 1);
  for (let s = 0; s < 3; s++) {
    const sy = 558 + s * 22;
    drawRect(ctx, 44, sy, 34, 17, PALETTE.furnitureMid);
    drawRect(ctx, 47, sy + 2, 5, 13, PALETTE.accentAmber);
    drawRect(ctx, 54, sy + 4, 5, 11, PALETTE.accentBlue);
    drawRect(ctx, 61, sy + 2, 6, 13, PALETTE.accentGreen);
    drawRect(ctx, 69, sy + 5, 5, 10, '#64748b');
  }

  // 5. Coffee Corner
  drawRoundedPanel(ctx, 40, 642, 102, 58, 4, PALETTE.furnitureMid, PALETTE.furnitureLight, 1.2);
  drawRect(ctx, 46, 648, 38, 21, PALETTE.furnitureDark);
  drawRect(ctx, 50, 651, 16, 14, '#3b4252');
  drawRect(ctx, 54, 658, 8, 3, PALETTE.accentAmber);
  drawRoundedPanel(ctx, 98, 656, 30, 30, 15, PALETTE.furnitureLight, PALETTE.furnitureDark, 1);
  drawRect(ctx, 107, 666, 5, 5, '#e2e8f0');
  drawRect(ctx, 115, 672, 5, 5, '#cbd5e1');
  ctx.font = 'bold 7.5px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.textMuted;
  ctx.fillText('CAFE', 48, 686);

  drawPlant(ctx, 318, 684);
}

function drawBtcFurniture(
  ctx: CanvasRenderingContext2D,
  bot: BotSnapshot | undefined,
  tick: number,
  isOffline: boolean
) {
  drawServerRack(ctx, 236, 66, 34, 74, tick, isOffline, PALETTE.accentBlue, PALETTE.accentAmber);
  drawServerRack(ctx, 990, 66, 34, 74, tick + 11, isOffline, PALETTE.accentBlue, PALETTE.accentAmber);

  // Strategy Whiteboard
  drawRoundedPanel(ctx, 300, 44, 140, 38, 3, PALETTE.furnitureMid, PALETTE.furnitureLight, 1.5);
  drawRect(ctx, 304, 48, 132, 30, '#e2e8f0');
  ctx.strokeStyle = PALETTE.accentBlue;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(312, 70);
  ctx.lineTo(334, 60);
  ctx.lineTo(356, 65);
  ctx.lineTo(382, 54);
  ctx.lineTo(410, 58);
  ctx.stroke();
  ctx.fillStyle = '#0f172a';
  ctx.font = 'bold 7.5px "JetBrains Mono", monospace';
  ctx.textAlign = 'left';
  ctx.fillText('BTC PLAYBOOK', 310, 54);

  // Wall Orderbook Screen
  drawRoundedPanel(ctx, 470, 42, 260, 42, 4, PALETTE.furnitureDark, PALETTE.accentBlue, 1.5);
  ctx.font = 'bold 8.5px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.accentBlue;
  ctx.fillText('BTC ORDERBOOK · EQUITY', 478, 54);
  const eq = bot?.metrics.equity_usd ?? 0;
  ctx.font = 'bold 9.5px "JetBrains Mono", monospace';
  ctx.fillStyle = isOffline ? '#fca5a5' : '#f1f5f9';
  ctx.fillText(`$${eq.toFixed(2)} · Open:${bot?.metrics.open_trades ?? 0}`, 478, 70);
  for (let i = 0; i < 6; i++) {
    const bw = 9 + ((i * 7 + (tick >> 4)) % 18);
    drawRect(ctx, 668, 49 + i * 5, bw, 3, i < 3 ? PALETTE.accentGreen : PALETTE.accentRed);
  }

  // Lounge Zone with woven dark rug, cushioned sofa + armrests + throw pillows + coffee table
  drawRoundedPanel(ctx, 760, 44, 220, 74, 5, PALETTE.furnitureDark, PALETTE.furnitureLight, 1.2);
  drawRect(ctx, 766, 50, 208, 62, '#181c24');
  // Rug trim border
  drawRect(ctx, 768, 52, 204, 1, 'rgba(59,130,246,0.28)');
  drawRect(ctx, 768, 109, 204, 1, 'rgba(59,130,246,0.28)');
  // Sofa frame + backrest + armrests
  drawRoundedPanel(ctx, 778, 55, 114, 30, 5, PALETTE.furnitureLight, '#3b4252', 1.2);
  drawRect(ctx, 780, 57, 110, 7, '#3b4252'); // backrest
  drawRect(ctx, 780, 58, 8, 25, '#3b4252'); // left armrest
  drawRect(ctx, 882, 58, 8, 25, '#3b4252'); // right armrest
  // 3 Seat cushions
  for (let c = 0; c < 3; c++) {
    drawRoundedPanel(ctx, 790 + c * 30, 66, 27, 16, 3, '#232936', '#334155', 1);
  }
  // Accent throw pillows
  drawRect(ctx, 791, 65, 8, 8, PALETTE.accentBlue);
  drawRect(ctx, 871, 65, 8, 8, PALETTE.accentAmber);
  // Lounge Coffee Table + mugs
  drawRoundedPanel(ctx, 902, 66, 48, 28, 4, PALETTE.furnitureMid, '#3b4252', 1.2);
  drawRect(ctx, 910, 74, 8, 8, '#e2e8f0');
  drawRect(ctx, 926, 78, 8, 8, '#cbd5e1');
  drawPlant(ctx, 965, 72);
}

function drawDerivFurniture(
  ctx: CanvasRenderingContext2D,
  bot: BotSnapshot | undefined,
  tick: number,
  isOffline: boolean
) {
  drawRoundedPanel(ctx, 980, 318, 204, 38, 4, PALETTE.furnitureDark, PALETTE.accentGreen, 1.5);
  ctx.textAlign = 'left';
  ctx.font = 'bold 8.5px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.accentGreen;
  ctx.fillText('RADAR SPIKES BOOM/CRASH', 988, 330);
  const limits = bot?.mt5_queue.placed_limit_count ?? 0;
  ctx.font = '500 8.5px "JetBrains Mono", monospace';
  ctx.fillStyle = isOffline ? '#fca5a5' : '#e2e8f0';
  ctx.fillText(`Setups LIMIT: ${limits} · Open: ${bot?.metrics.open_trades ?? 0}`, 988, 344);

  drawServerRack(ctx, 1184, 368, 36, 74, tick + 5, isOffline, PALETTE.accentGreen, PALETTE.accentViolet);

  drawRoundedPanel(ctx, 1156, 636, 62, 64, 4, PALETTE.furnitureMid, PALETTE.furnitureLight, 1.2);
  drawRect(ctx, 1176, 644, 22, 30, '#3b4252');
  drawRect(ctx, 1179, 646, 16, 12, '#38bdf8');
  drawRect(ctx, 1181, 661, 12, 7, PALETTE.furnitureDark);
  ctx.font = 'bold 7.5px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.textMuted;
  ctx.fillText('AGUA', 1176, 688);

  drawPlant(ctx, 942, 684);
}

export function drawBridgeRoomDetails(
  ctx: CanvasRenderingContext2D,
  snapshot: HubSnapshot | null,
  tick: number,
  hasPulse: boolean
) {
  const { x: sx, y: sy, w: sw, h: sh } = BRIDGE_HDMI_SCREEN;
  const consolidated = snapshot?.consolidated;
  const orch = snapshot?.orchestrator;
  const cp = orch?.control_plane;
  const risk = orch?.aggregated_risk;
  const anomalies = orch?.active_anomalies ?? [];
  const pendingQueue = consolidated?.pending_mt5_orders ?? 0;
  const activeBots = consolidated?.active_bots ?? 0;

  const masterState = cp?.global_state ?? 'RUNNING';
  const masterColor =
    masterState === 'RUNNING'
      ? PALETTE.accentGreen
      : masterState === 'PAUSED' || masterState === 'SAFE_MODE'
      ? PALETTE.accentAmber
      : PALETTE.accentRed;

  const critAnomCount = anomalies.filter((a) => a.severity === 'CRITICAL').length;
  const anomCount = anomalies.length;
  const anomColor =
    critAnomCount > 0
      ? PALETTE.accentRed
      : anomCount > 0
      ? PALETTE.accentAmber
      : PALETTE.accentGreen;

  const bridgeStatus = consolidated?.bridge_status ?? 'offline';
  const statusColor =
    masterState !== 'RUNNING'
      ? masterColor
      : bridgeStatus === 'online'
      ? PALETTE.accentGreen
      : bridgeStatus === 'degraded'
      ? PALETTE.accentAmber
      : PALETTE.accentRed;

  const activeLimits = snapshot
    ? Object.values(snapshot.bots).reduce(
        (sum, b) => sum + (b.mt5_queue.placed_limit_count ?? b.mt5_queue.place_limit_count ?? 0),
        0
      )
    : 0;
  const openTrades = consolidated?.open_trades ?? 0;
  const latency =
    consolidated?.avg_latency_ms != null
      ? `${consolidated.avg_latency_ms} ms`
      : pendingQueue === 0 && activeBots > 0
      ? 'LIVE'
      : 'EA Sync';

  // Giant HDMI1 panel lowered 22px (y=340) well clear of the SALA CENTRAL title
  drawRoundedPanel(ctx, sx - 4, sy - 4, sw + 8, sh + 8, 6, '#0b0d11', PALETTE.wallBase, 2);
  drawRoundedPanel(
    ctx,
    sx,
    sy,
    sw,
    sh,
    4,
    '#0d1118',
    hasPulse ? PALETTE.accentGreen : statusColor,
    hasPulse ? 2.2 : 1.5
  );

  ctx.fillStyle = 'rgba(255, 255, 255, 0.02)';
  for (let ly = sy + 4; ly < sy + sh - 4; ly += 5) {
    ctx.fillRect(sx + 4, ly, sw - 8, 1);
  }

  drawRoundedPanel(ctx, sx + 8, sy + 6, 42, 15, 3, PALETTE.furnitureMid, PALETTE.accentBlue, 1);
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.font = 'bold 8px "JetBrains Mono", monospace';
  ctx.fillStyle = '#93c5fd';
  ctx.fillText('HDMI1', sx + 29, sy + 13.5);

  ctx.textAlign = 'left';
  ctx.font = 'bold 10px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.textPrimary;
  ctx.fillText('CONTROL PLANE · MT5', sx + 56, sy + 14);

  // Active Anomalies pill
  const anomBadgeW = 72;
  const anomX = sx + sw - 178;
  drawRoundedPanel(ctx, anomX, sy + 5, anomBadgeW, 17, 4, `${anomColor}20`, anomColor, 1);
  ctx.textAlign = 'center';
  ctx.font = 'bold 8.5px "JetBrains Mono", monospace';
  ctx.fillStyle = anomColor;
  ctx.fillText(`${anomCount} ANOM`, anomX + anomBadgeW / 2, sy + 13.5);

  // Master Control State Badge (RUNNING / PAUSED / MT5_OFFLINE / KILL_SWITCH)
  const badgeW = 94;
  const badgeX = sx + sw - badgeW - 7;
  drawRoundedPanel(ctx, badgeX, sy + 5, badgeW, 17, 4, `${masterColor}24`, masterColor, 1);
  drawRect(ctx, badgeX + 6, sy + 11, 5, 5, masterColor);
  ctx.textAlign = 'left';
  ctx.font = 'bold 8.5px "JetBrains Mono", monospace';
  ctx.fillStyle = masterColor;
  ctx.fillText(masterState, badgeX + 15, sy + 13.5);

  const cellY = sy + 27;
  const cellH = 40;
  const cellW = 88;
  const cells = [
    { label: 'LIMIT ACTIVAS', value: `${activeLimits}`, color: PALETTE.accentGreen },
    { label: 'COLA SIN PROC.', value: `${pendingQueue}`, color: pendingQueue > 0 ? PALETTE.accentAmber : PALETTE.accentGreen },
    { label: 'OPEN TRADES', value: `${openTrades}`, color: PALETTE.accentBlue },
    { label: 'LATENCIA', value: latency, color: latency === 'LIVE' ? PALETTE.accentGreen : '#e2e8f0' },
  ];

  cells.forEach((c, idx) => {
    const cx = sx + 10 + idx * (cellW + 9);
    drawRoundedPanel(ctx, cx, cellY, cellW, cellH, 4, PALETTE.furnitureDark, PALETTE.wallBase, 1);
    ctx.textAlign = 'left';
    ctx.font = '600 7px "JetBrains Mono", monospace';
    ctx.fillStyle = PALETTE.textMuted;
    ctx.fillText(c.label, cx + 6, cellY + 11);
    ctx.font = 'bold 13px "JetBrains Mono", monospace';
    ctx.fillStyle = c.color;
    ctx.fillText(c.value, cx + 6, cellY + 27);
  });

  // Aggregated Daily Risk Bar (Daily PnL / Max DD)
  const barY = sy + 72;
  const barW = sw - 20;
  drawRoundedPanel(ctx, sx + 10, barY, barW, 25, 4, '#111622', PALETTE.wallBase, 1);
  const dailyTotal = risk?.total_daily_pnl_usd ?? consolidated?.daily_pnl_usd ?? 0;
  const dailyDd = risk?.daily_drawdown_usd ?? Math.max(0, -dailyTotal);
  const maxDd = risk?.max_daily_dd_usd ?? 150;
  const utilPct = Math.min(100, Math.max(0, risk?.dd_utilization_pct ?? (maxDd > 0 ? (dailyDd / maxDd) * 100 : 0)));
  const riskColor =
    utilPct >= 80 ? PALETTE.accentRed : utilPct >= 45 ? PALETTE.accentAmber : PALETTE.accentGreen;

  ctx.textAlign = 'left';
  ctx.font = 'bold 8px "JetBrains Mono", monospace';
  ctx.fillStyle = PALETTE.textMuted;
  ctx.fillText('RIESGO DIARIO', sx + 17, barY + 9);

  ctx.textAlign = 'right';
  ctx.fillStyle = dailyTotal >= 0 ? PALETTE.accentGreen : riskColor;
  const pnlSign = dailyTotal >= 0 ? '+' : '';
  ctx.fillText(
    `${pnlSign}$${dailyTotal.toFixed(2)}  |  DD $${dailyDd.toFixed(1)} / $${maxDd.toFixed(0)} (${utilPct.toFixed(0)}%)`,
    sx + barW + 3,
    barY + 9
  );

  // Progress bar track & fill
  const trackX = sx + 17;
  const trackY = barY + 16;
  const trackW = barW - 14;
  drawRect(ctx, trackX, trackY, trackW, 5, '#1e293b');
  const fillW = Math.max(2, Math.round((trackW * utilPct) / 100));
  drawRect(ctx, trackX, trackY, utilPct > 0 ? fillW : 2, 5, riskColor);

  // 4 Corner Plants
  drawPlant(ctx, 408, 344);
  drawPlant(ctx, 852, 344);
  drawPlant(ctx, 408, 686);
  drawPlant(ctx, 852, 686);

  // Aligned Ergonomic Chairs around MT5 Bridge Conference Table
  const { x: tx, y: ty, w: tw, h: th } = BRIDGE_TABLE_RECT;
  const chairCols = [tx + 32, tx + 86, tx + 140, tx + 194];
  chairCols.forEach((cx) => {
    // Top row chairs
    drawRoundedPanel(ctx, cx - 10, ty - 16, 20, 13, 3, PALETTE.furnitureMid, PALETTE.furnitureLight, 1);
    drawRect(ctx, cx - 8, ty - 15, 16, 3, '#3b4252');
    // Bottom row chairs
    drawRoundedPanel(ctx, cx - 10, ty + th + 3, 20, 13, 3, PALETTE.furnitureMid, PALETTE.furnitureLight, 1);
    drawRect(ctx, cx - 8, ty + th + 12, 16, 3, '#3b4252');
  });
  // Side chairs
  drawRoundedPanel(ctx, tx - 16, ty + 18, 13, 20, 3, PALETTE.furnitureMid, PALETTE.furnitureLight, 1);
  drawRoundedPanel(ctx, tx - 16, ty + 48, 13, 20, 3, PALETTE.furnitureMid, PALETTE.furnitureLight, 1);
  drawRoundedPanel(ctx, tx + tw + 3, ty + 18, 13, 20, 3, PALETTE.furnitureMid, PALETTE.furnitureLight, 1);
  drawRoundedPanel(ctx, tx + tw + 3, ty + 48, 13, 20, 3, PALETTE.furnitureMid, PALETTE.furnitureLight, 1);

  // Long Conference Table
  drawRect(ctx, tx + 4, ty + th, tw - 4, 7, 'rgba(0, 0, 0, 0.45)');
  drawRoundedPanel(ctx, tx, ty, tw, th, 7, PALETTE.furnitureMid, PALETTE.wallTop, 2);
  drawRoundedPanel(ctx, tx + 7, ty + 7, tw - 14, th - 15, 4, PALETTE.furnitureLight);

  const mx = tx + tw / 2 - 46;
  const my = ty + 18;
  drawRoundedPanel(ctx, mx, my, 92, 50, 4, PALETTE.furnitureDark, statusColor, 1);
  for (let i = 0; i < 7; i++) {
    const bh = 6 + Math.abs(((tick >> 3) + i * 5) % 24);
    drawRect(
      ctx,
      mx + 9 + i * 11,
      my + 41 - bh,
      6,
      bh,
      i % 2 === 0 ? PALETTE.accentBlue : statusColor
    );
  }
}

/** LAYER 2: Wall screens, furniture, racks, vaults and conference table */
export function drawFurnitureAndScreensLayer(
  ctx: CanvasRenderingContext2D,
  snapshot: HubSnapshot | null,
  hoveredObject: InteractiveObject | null,
  tick: number,
  hasPulse: boolean
) {
  const bots = snapshot?.bots;
  const isOffline = (id: BotId): boolean => {
    const b = bots?.[id];
    if (!b) return false;
    return (
      b.node_state === 'down' ||
      b.status.active_state !== 'active' ||
      b.status.killswitch_active
    );
  };

  drawOroFurniture(ctx, bots?.oro, tick, isOffline('oro'));
  drawBtcFurniture(ctx, bots?.btc, tick, isOffline('btc'));
  drawDerivFurniture(ctx, bots?.deriv, tick, isOffline('deriv'));
  drawBridgeRoomDetails(ctx, snapshot, tick, hasPulse);

  if (hoveredObject) {
    const r = hoveredObject.rect;
    ctx.save();
    ctx.strokeStyle = '#e2e8f0';
    ctx.lineWidth = 2;
    ctx.shadowColor = '#3b82f6';
    ctx.shadowBlur = 10;
    ctx.strokeRect(r.x - 2, r.y - 2, r.w + 4, r.h + 4);
    ctx.restore();
  }

  (['oro', 'btc', 'deriv'] as const).forEach((id) => {
    if (isOffline(id)) {
      const { x, y, w, h } = ROOM_CONFIGS[id].bounds;
      drawRect(ctx, x + 2, y + 30, w - 4, h - 32, 'rgba(15, 6, 8, 0.42)');
    }
  });
}

/** LAYER 4: Crisp single-line screen-space nameplate under feet */
export function drawScreenNameplate(
  ctx: CanvasRenderingContext2D,
  sx: number,
  sy: number,
  displayName: string,
  dotColor: string,
  isSelected: boolean
) {
  const label = formatCompactAgentName(displayName);
  ctx.font = '600 9.5px "JetBrains Mono", monospace';
  const textW = ctx.measureText(label).width;
  const pillW = Math.ceil(textW + 19);
  const pillH = 16;
  const pxX = Math.round(sx - pillW / 2);
  const pxY = Math.round(sy + 4);

  drawRoundedPanel(
    ctx,
    pxX,
    pxY,
    pillW,
    pillH,
    4,
    'rgba(15, 17, 21, 0.92)',
    isSelected ? PALETTE.accentBlue : '#2d3545',
    isSelected ? 1.6 : 1
  );

  ctx.beginPath();
  ctx.arc(pxX + 7.5, pxY + pillH / 2, 2.8, 0, Math.PI * 2);
  ctx.fillStyle = dotColor;
  ctx.fill();

  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = isSelected ? '#93c5fd' : '#f1f5f9';
  ctx.fillText(label, pxX + 14, pxY + pillH / 2 + 0.5);
}

function rectsOverlapAABB(a: Rect, b: Rect, pad = 6): boolean {
  return (
    a.x < b.x + b.w + pad &&
    a.x + a.w + pad > b.x &&
    a.y < b.y + b.h + pad &&
    a.y + a.h + pad > b.y
  );
}

/** LAYER 5: AABB collision resolution against HDMI1 and already-placed bubbles */
export function resolveScreenBubbleCollisions(
  bubbles: ScreenSpeechBubble[],
  forbiddenRect: Rect,
  viewW: number,
  viewH: number
) {
  const placed: Rect[] = [forbiddenRect];

  for (const b of bubbles) {
    const candidates: Array<{ x: number; y: number; tailDir: 'down' | 'up' }> = [
      // 1. Default: directly above head
      {
        x: Math.max(8, Math.min(viewW - b.w - 8, Math.round(b.anchorX - b.w / 2))),
        y: Math.max(66, Math.round(b.headY - b.h - 10)),
        tailDir: 'down',
      },
      // 2. Inverted below feet
      {
        x: Math.max(8, Math.min(viewW - b.w - 8, Math.round(b.anchorX - b.w / 2))),
        y: Math.min(viewH - b.h - 54, Math.round(b.footY + 24)),
        tailDir: 'up',
      },
      // 3. Shifted right
      {
        x: Math.max(8, Math.min(viewW - b.w - 8, Math.round(b.anchorX + 24))),
        y: Math.max(66, Math.round(b.headY - b.h / 2)),
        tailDir: 'down',
      },
      // 4. Shifted left
      {
        x: Math.max(8, Math.min(viewW - b.w - 8, Math.round(b.anchorX - b.w - 24))),
        y: Math.max(66, Math.round(b.headY - b.h / 2)),
        tailDir: 'down',
      },
    ];

    let chosen = candidates[0];
    let foundFree = false;
    for (const c of candidates) {
      const box = { x: c.x, y: c.y, w: b.w, h: b.h };
      if (!placed.some((p) => rectsOverlapAABB(box, p, 6))) {
        chosen = c;
        foundFree = true;
        break;
      }
    }

    if (!foundFree) {
      // Push downward past colliding box
      const box = { x: chosen.x, y: chosen.y, w: b.w, h: b.h };
      for (const p of placed) {
        if (rectsOverlapAABB(box, p, 6)) {
          box.y = Math.min(viewH - b.h - 54, p.y + p.h + 8);
        }
      }
      chosen = { x: box.x, y: box.y, tailDir: 'down' };
    }

    b.x = chosen.x;
    b.y = chosen.y;
    b.tailDir = chosen.tailDir;
    b.tailX = Math.max(b.x + 12, Math.min(b.x + b.w - 12, Math.round(b.anchorX)));
    placed.push({ x: b.x, y: b.y, w: b.w, h: b.h });
  }
}

export function drawScreenSpeechBubble(
  ctx: CanvasRenderingContext2D,
  b: ScreenSpeechBubble
) {
  drawRect(ctx, b.x + 2, b.y + 3, b.w, b.h, 'rgba(0, 0, 0, 0.55)');
  drawRoundedPanel(ctx, b.x, b.y, b.w, b.h, 6, '#12151c', b.accent, 1.5);

  ctx.beginPath();
  if (b.tailDir === 'down') {
    ctx.moveTo(b.tailX - 5, b.y + b.h);
    ctx.lineTo(b.tailX + 5, b.y + b.h);
    ctx.lineTo(b.tailX, b.y + b.h + 6);
  } else {
    ctx.moveTo(b.tailX - 5, b.y);
    ctx.lineTo(b.tailX + 5, b.y);
    ctx.lineTo(b.tailX, b.y - 6);
  }
  ctx.closePath();
  ctx.fillStyle = b.accent;
  ctx.fill();

  ctx.textAlign = 'left';
  ctx.textBaseline = 'middle';
  ctx.font = 'bold 10px "JetBrains Mono", monospace';
  ctx.fillStyle = b.accent;
  ctx.fillText(b.speaker, b.x + 9, b.y + 12);

  ctx.font = '500 10.5px "JetBrains Mono", monospace';
  ctx.fillStyle = '#f1f5f9';
  b.lines.forEach((ln, idx) => {
    ctx.fillText(ln, b.x + 9, b.y + 26 + idx * 14);
  });
}

export function drawSignalPulses(
  ctx: CanvasRenderingContext2D,
  pulses: SignalPulse[]
) {
  for (const p of pulses) {
    const cx = p.x + (p.targetX - p.x) * p.progress;
    const cy = p.y + (p.targetY - p.y) * p.progress;
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, 7 * (1 - p.progress * 0.4), 0, Math.PI * 2);
    ctx.fillStyle = `${p.color}44`;
    ctx.fill();

    ctx.beginPath();
    ctx.arc(cx, cy, 3.5, 0, Math.PI * 2);
    ctx.fillStyle = p.color;
    ctx.fill();
    ctx.restore();
  }
}

export function getObjectTooltipLines(
  obj: InteractiveObject,
  snapshot: HubSnapshot | null
): { title: string; subtitle: string; detail: string } {
  const bots = snapshot?.bots;
  if (obj.botId === 'bridge') {
    const c = snapshot?.consolidated;
    const orch = snapshot?.orchestrator;
    const st = orch?.control_plane?.global_state ?? 'RUNNING';
    const anomCnt = orch?.active_anomalies?.length ?? 0;
    const dd = orch?.aggregated_risk?.daily_drawdown_usd ?? 0;
    const maxDd = orch?.aggregated_risk?.max_daily_dd_usd ?? 150;
    return {
      title: obj.title,
      subtitle: `Estado: ${st} · Anomalías: ${anomCnt} · DD: $${dd.toFixed(1)}/$${maxDd.toFixed(0)}`,
      detail: `Bridge: ${(c?.bridge_status ?? 'offline').toUpperCase()} · Open: ${c?.open_trades ?? 0} · ${obj.hint}`,
    };
  }

  const b = bots?.[obj.botId];
  if (!b) {
    return { title: obj.title, subtitle: obj.hint, detail: '' };
  }

  if (obj.kind === 'lounge' || obj.kind === 'board' || obj.kind === 'vault') {
    const upMin = Math.floor((b.status.uptime_seconds || 0) / 60);
    return {
      title: obj.title,
      subtitle: `Uptime: ${upMin}m · Win Rate: ${b.metrics.win_rate_pct.toFixed(1)}% · DD: ${b.metrics.drawdown_pct.toFixed(1)}%`,
      detail: `Net PnL: $${b.metrics.net_pnl_usd.toFixed(2)} · Daily: $${b.metrics.daily_pnl_usd.toFixed(2)}`,
    };
  }

  return {
    title: obj.title,
    subtitle: `${b.status.service_name} (${b.status.active_state})`,
    detail: obj.hint,
  };
}

export function findHoveredObject(
  wx: number,
  wy: number,
  hitPadding = 0
): InteractiveObject | null {
  for (const obj of INTERACTIVE_OBJECTS) {
    const r = obj.rect;
    if (
      wx >= r.x - hitPadding &&
      wx <= r.x + r.w + hitPadding &&
      wy >= r.y - hitPadding &&
      wy <= r.y + r.h + hitPadding
    ) {
      return obj;
    }
  }
  return null;
}
