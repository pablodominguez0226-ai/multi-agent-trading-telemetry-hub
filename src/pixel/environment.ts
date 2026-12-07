import { formatPnlUsd, normalizeUsd } from "../utils/pnl";

export const CANVAS_W = 1440;
export const CANVAS_H = 810;
export const LED_WALL_BOTTOM = 264;
export const WALL_TRIM_BOTTOM = 274;
export const FLOOR_TOP = 276;

export interface CandlePoint {
  o: number;
  h: number;
  l: number;
  c: number;
}

export function drawPixelRect(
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

export function drawRoomBackdrop(
  ctx: CanvasRenderingContext2D,
  roomTheme: any,
  tick: number
) {
  // Upper wall background
  drawPixelRect(ctx, 0, 0, CANVAS_W, WALL_TRIM_BOTTOM, roomTheme.wallBottom);
  drawPixelRect(ctx, 0, 0, CANVAS_W, 140, roomTheme.wallTop);

  // Subtle vertical wall panels on left & right of LED wall
  for (let x = 18; x < CANVAS_W; x += 72) {
    drawPixelRect(ctx, x, 0, 3, WALL_TRIM_BOTTOM, "rgba(0,0,0,0.22)");
  }

  // Baseboard / Neon trim separating upper wall from floor
  drawPixelRect(ctx, 0, LED_WALL_BOTTOM, CANVAS_W, 10, "#0b0f19");
  drawPixelRect(ctx, 0, LED_WALL_BOTTOM + 3, CANVAS_W, 3, roomTheme.trimColor);
  drawPixelRect(ctx, 0, WALL_TRIM_BOTTOM, CANVAS_W, 4, "#06080f");

  // 16-bit tiled studio floor (strictly below WALL_TRIM_BOTTOM)
  const tile = 36;
  for (let y = FLOOR_TOP; y < CANVAS_H; y += tile) {
    const row = Math.floor((y - FLOOR_TOP) / tile);
    for (let x = 0; x < CANVAS_W; x += tile) {
      const col = Math.floor(x / tile);
      const isAlt = (row + col) % 2 === 0;
      drawPixelRect(
        ctx,
        x,
        y,
        tile,
        tile,
        isAlt ? roomTheme.floorA : roomTheme.floorB
      );
      // 3px bevel grid line
      drawPixelRect(ctx, x, y, tile, 2, roomTheme.floorGrid);
      drawPixelRect(ctx, x, y, 2, tile, roomTheme.floorGrid);
    }
  }

  // Subtle floor carpet zone under War Room
  const rugX = 486;
  const rugY = 446;
  const rugW = 468;
  const rugH = 228;
  drawPixelRect(ctx, rugX, rugY, rugW, rugH, "rgba(8, 12, 22, 0.55)");
  drawPixelRect(ctx, rugX, rugY, rugW, 3, roomTheme.accent);
  drawPixelRect(ctx, rugX, rugY + rugH - 3, rugW, 3, roomTheme.accent);
  drawPixelRect(ctx, rugX, rugY, 3, rugH, roomTheme.accent);
  drawPixelRect(ctx, rugX + rugW - 3, rugY, 3, rugH, roomTheme.accent);

  // Corner server racks (left & right back edges, strictly below LED wall)
  drawServerRack(ctx, 18, 286, roomTheme.accent, roomTheme.secondaryAccent, tick);
  drawServerRack(ctx, CANVAS_W - 66, 286, roomTheme.secondaryAccent, roomTheme.accent, tick + 15);
}

function drawServerRack(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  accentA: string,
  accentB: string,
  tick: number
) {
  drawPixelRect(ctx, x, y, 48, 108, "#0b0f19");
  drawPixelRect(ctx, x + 3, y + 3, 42, 102, "#151c2c");
  for (let row = 0; row < 5; row++) {
    const sy = y + 9 + row * 19;
    drawPixelRect(ctx, x + 6, sy, 36, 14, "#0d121d");
    const blinkA = ((tick >> 3) + row) % 3 !== 0;
    const blinkB = ((tick >> 4) + row * 2) % 2 === 0;
    drawPixelRect(ctx, x + 10, sy + 5, 4, 4, blinkA ? accentA : "#334155");
    drawPixelRect(ctx, x + 18, sy + 5, 4, 4, blinkB ? accentB : "#334155");
    drawPixelRect(ctx, x + 28, sy + 6, 10, 2, "#334155");
  }
}

export function drawPanoramicLedWall(
  ctx: CanvasRenderingContext2D,
  roomTheme: any,
  roomState: any,
  candles: CandlePoint[],
  tick: number,
  promoMode: boolean
) {
  const wallX = 24;
  const wallY = 12;
  const wallW = CANVAS_W - 48;
  const wallH = LED_WALL_BOTTOM - wallY - 6;

  // Outer metallic bezel
  drawPixelRect(ctx, wallX - 4, wallY - 4, wallW + 8, wallH + 8, "#070a12");
  drawPixelRect(ctx, wallX - 2, wallY - 2, wallW + 4, wallH + 4, roomTheme.ledBezel);
  drawPixelRect(ctx, wallX, wallY, wallW, wallH, roomTheme.ledBg);

  // Subtle LED pixel matrix scanlines
  ctx.fillStyle = "rgba(255,255,255,0.02)";
  for (let sy = wallY; sy < wallY + wallH; sy += 6) {
    ctx.fillRect(wallX, sy, wallW, 2);
  }

  const metrics = roomState?.metrics || {};
  const systemStatus = roomState?.system_status || "ACTIVE";
  const isPaused = systemStatus === "PAUSED";
  const price = Number(roomState?.price || 0);
  const netPnl = normalizeUsd(metrics.net_pnl_usd);
  const realPnl = normalizeUsd(metrics.realized_pnl_usd);
  const flotPnl = normalizeUsd(metrics.floating_pnl_usd);
  const winRate = Number(metrics.win_rate_pct ?? metrics.win_rate ?? 0);
  const rrRatio = Number(metrics.rr_ratio || 1.65);
  const activeCount = Number(metrics.active_count || 0);
  const pendingCount = Number(metrics.pending_count || 0);
  const roomAgents = Array.isArray(roomState?.agents) ? roomState.agents : [];
  const shieldActive = roomAgents.some(
    (a: any) => a?.status === "shield_active"
  );

  // --- Header Strip inside LED Wall ---
  const headH = 44;
  drawPixelRect(ctx, wallX + 3, wallY + 3, wallW - 6, headH, "rgba(15, 23, 42, 0.85)");
  drawPixelRect(ctx, wallX + 3, wallY + headH + 3, wallW - 6, 3, roomTheme.accent);

  ctx.textBaseline = "middle";
  ctx.textAlign = "left";
  ctx.font = "bold 22px 'JetBrains Mono', monospace";
  ctx.fillStyle = roomTheme.accent;
  ctx.fillText(roomTheme.title, wallX + 18, wallY + 25);

  // Symbol & Live Price
  const symbolLabel = roomState?.symbol || "QUANT";
  const priceText =
    price > 0
      ? price >= 1000
        ? `$${price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
        : `${price.toFixed(2)}`
      : "FEED STANDBY";
  ctx.font = "bold 17px 'JetBrains Mono', monospace";
  ctx.fillStyle = "#e2e8f0";
  ctx.fillText(`${symbolLabel}  ${priceText}`, wallX + 340, wallY + 25);

  // ACTIVE / PAUSED Pixel Badge
  const badgeX = wallX + 640;
  const badgeW = 128;
  drawPixelRect(
    ctx,
    badgeX,
    wallY + 10,
    badgeW,
    28,
    isPaused ? "#4c0519" : "#064e3b"
  );
  drawPixelRect(
    ctx,
    badgeX,
    wallY + 10,
    badgeW,
    3,
    isPaused ? "#f43f5e" : "#10b981"
  );
  drawPixelRect(
    ctx,
    badgeX + 10,
    wallY + 20,
    8,
    8,
    isPaused
      ? "#f43f5e"
      : (tick >> 4) % 2 === 0
      ? "#34d399"
      : "#10b981"
  );
  ctx.font = "bold 15px 'JetBrains Mono', monospace";
  ctx.fillStyle = isPaused ? "#fda4af" : "#6ee7b7";
  ctx.fillText(systemStatus, badgeX + 26, wallY + 25);

  // SHIELD / PROMO indicator on header right
  ctx.textAlign = "right";
  if (promoMode) {
    drawPixelRect(ctx, wallX + wallW - 266, wallY + 10, 248, 28, "#451a03");
    drawPixelRect(ctx, wallX + wallW - 266, wallY + 10, 248, 3, "#fbbf24");
    ctx.fillStyle = "#fde68a";
    ctx.font = "bold 14px 'JetBrains Mono', monospace";
    ctx.fillText("LIVE AI QUANT FLOOR", wallX + wallW - 18, wallY + 25);
  } else if (shieldActive) {
    drawPixelRect(ctx, wallX + wallW - 230, wallY + 10, 212, 28, "#064e3b");
    drawPixelRect(ctx, wallX + wallW - 230, wallY + 10, 212, 3, "#34d399");
    ctx.fillStyle = "#6ee7b7";
    ctx.font = "bold 14px 'JetBrains Mono', monospace";
    ctx.fillText("PROFIT-LOCK SHIELD", wallX + wallW - 18, wallY + 25);
  } else {
    ctx.fillStyle = "#94a3b8";
    ctx.font = "bold 14px 'JetBrains Mono', monospace";
    ctx.fillText(
      `PLAYBOOK: ${metrics.playbook || "CONFLUENCE"}`,
      wallX + wallW - 18,
      wallY + 25
    );
  }

  // --- Left/Center Zone: Real-time Animated Japanese Candlesticks ---
  const chartX = wallX + 18;
  const chartY = wallY + headH + 16;
  const chartW = 790;
  const chartH = wallH - headH - 28;

  drawPixelRect(ctx, chartX, chartY, chartW, chartH, "rgba(7, 11, 20, 0.92)");
  drawPixelRect(ctx, chartX, chartY, chartW, 2, "#1e293b");
  drawPixelRect(ctx, chartX, chartY + chartH - 2, chartW, 2, "#1e293b");

  // Chart grid lines
  for (let i = 1; i <= 3; i++) {
    const gy = chartY + Math.round((chartH * i) / 4);
    drawPixelRect(ctx, chartX + 4, gy, chartW - 8, 1, "rgba(51, 65, 85, 0.45)");
  }

  if (candles.length > 0) {
    let minL = Infinity;
    let maxH = -Infinity;
    for (const c of candles) {
      if (c.l < minL) minL = c.l;
      if (c.h > maxH) maxH = c.h;
    }
    const span = Math.max(1e-6, maxH - minL);
    const pad = span * 0.12;
    const lo = minL - pad;
    const hi = maxH + pad;
    const toY = (val: number) =>
      chartY + chartH - 12 - ((val - lo) / (hi - lo)) * (chartH - 24);

    const stepX = Math.floor((chartW - 28) / candles.length);
    const bodyW = Math.max(8, Math.floor(stepX * 0.62));

    // EMA pixel line
    ctx.fillStyle = "rgba(250, 204, 21, 0.55)";
    for (let i = 0; i < candles.length; i++) {
      const ema = (candles[i].o + candles[i].c) * 0.5;
      const ex = chartX + 14 + i * stepX + Math.floor(bodyW / 2);
      const ey = toY(ema);
      drawPixelRect(ctx, ex, ey, stepX, 3, "rgba(250, 204, 21, 0.45)");
    }

    // Candlesticks
    for (let i = 0; i < candles.length; i++) {
      const c = candles[i];
      const bull = c.c >= c.o;
      const color = bull ? roomTheme.candleUp : roomTheme.candleDown;
      const cx = chartX + 14 + i * stepX;
      const wickX = cx + Math.floor(bodyW / 2) - 1;
      const yH = toY(c.h);
      const yL = toY(c.l);
      const yTop = Math.min(toY(c.o), toY(c.c));
      const yBot = Math.max(toY(c.o), toY(c.c));
      const bH = Math.max(4, yBot - yTop);

      drawPixelRect(ctx, wickX, yH, 3, Math.max(3, yL - yH), color);
      drawPixelRect(ctx, cx, yTop, bodyW, bH, color);
      // 1px highlight on bullish body
      if (bull && bodyW >= 8) {
        drawPixelRect(ctx, cx + 2, yTop + 2, 2, Math.max(1, bH - 4), "#ffffff66");
      }
    }

    // Last price dashed marker
    const lastC = candles[candles.length - 1];
    const ly = Math.round(toY(lastC.c));
    for (let dx = chartX + 8; dx < chartX + chartW - 8; dx += 14) {
      drawPixelRect(ctx, dx, ly, 8, 2, "rgba(226, 232, 240, 0.45)");
    }
  }

  if (isPaused) {
    drawPixelRect(ctx, chartX, chartY, chartW, chartH, "rgba(15, 23, 42, 0.48)");
    ctx.textAlign = "center";
    ctx.font = "bold 20px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#fda4af";
    ctx.fillText("ENGINE PAUSED • STANDBY", chartX + chartW / 2, chartY + chartH / 2);
  }

  // --- Right Zone: Live KPI Readout ---
  const kpiX = chartX + chartW + 18;
  const kpiY = chartY;
  const kpiW = wallX + wallW - kpiX - 18;
  const kpiH = chartH;

  drawPixelRect(ctx, kpiX, kpiY, kpiW, kpiH, "rgba(11, 17, 32, 0.94)");
  drawPixelRect(ctx, kpiX, kpiY, kpiW, 3, roomTheme.secondaryAccent);

  // NET PNL USD Box
  ctx.textAlign = "left";
  ctx.font = "bold 12px 'JetBrains Mono', monospace";
  ctx.fillStyle = "#94a3b8";
  ctx.fillText("NET PNL USD", kpiX + 16, kpiY + 20);

  ctx.font = "bold 30px 'JetBrains Mono', monospace";
  ctx.fillStyle = netPnl > 0 ? "#34d399" : netPnl < 0 ? "#f87171" : "#e2e8f0";
  ctx.fillText(formatPnlUsd(netPnl), kpiX + 16, kpiY + 50);

  ctx.font = "bold 13px 'JetBrains Mono', monospace";
  ctx.fillStyle = "#cbd5e1";
  ctx.fillText(
    `REAL ${formatPnlUsd(realPnl)}  |  FLOT ${formatPnlUsd(flotPnl)}`,
    kpiX + 16,
    kpiY + 78
  );

  // Bottom 3 KPI tiles inside LED Wall
  const tileY = kpiY + 98;
  const tileH = kpiH - 110;
  const tileGap = 10;
  const tileW = Math.floor((kpiW - 32 - tileGap * 2) / 3);

  const tiles = [
    {
      label: "WIN RATE",
      value: `${winRate.toFixed(1)}%`,
      color: "#34d399",
    },
    {
      label: "RATIO R:R",
      value: `1:${rrRatio.toFixed(2)}`,
      color: "#fbbf24",
    },
    {
      label: "ORDENES",
      value: `${activeCount}A / ${pendingCount}P`,
      color: "#38bdf8",
    },
  ];

  tiles.forEach((t, idx) => {
    const tx = kpiX + 16 + idx * (tileW + tileGap);
    drawPixelRect(ctx, tx, tileY, tileW, tileH, "#131c31");
    drawPixelRect(ctx, tx, tileY, tileW, 2, "#334155");
    ctx.textAlign = "left";
    ctx.font = "bold 11px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(t.label, tx + 10, tileY + 20);
    ctx.font = "bold 18px 'JetBrains Mono', monospace";
    ctx.fillStyle = t.color;
    ctx.fillText(t.value, tx + 10, tileY + 46);
  });
}

export function drawDeskStation(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  roomTheme: any,
  isPaused: boolean,
  tick: number,
  seed: number
) {
  // Desk sits slightly behind/above the seated agent (desk center x, y)
  const dw = 120;
  const dh = 42;
  const dx = Math.round(x - dw / 2);
  const dy = Math.round(y - 66);

  // Desk shadow
  drawPixelRect(ctx, dx + 4, dy + dh, dw - 4, 8, "rgba(0,0,0,0.4)");

  // Desk front & tabletop
  drawPixelRect(ctx, dx, dy, dw, dh, roomTheme.deskFront);
  drawPixelRect(ctx, dx, dy, dw, 24, roomTheme.deskTop);
  drawPixelRect(ctx, dx, dy + 22, dw, 3, roomTheme.deskTrim);

  // Dual pixel monitors
  for (let m = 0; m < 2; m++) {
    const mx = dx + 14 + m * 48;
    const my = dy - 18;
    drawPixelRect(ctx, mx, my, 42, 27, "#070b12");
    drawPixelRect(ctx, mx + 3, my + 3, 36, 21, isPaused ? "#0f172a" : "#071422");
    // Monitor stand
    drawPixelRect(ctx, mx + 17, my + 27, 8, 5, "#334155");

    if (!isPaused) {
      // Animated mini pixel chart bars on screens
      for (let b = 0; b < 5; b++) {
        const bh = 4 + (((tick >> 4) + b * 3 + m * 5 + seed) % 12);
        const col =
          (b + m + seed) % 2 === 0
            ? roomTheme.accent
            : roomTheme.secondaryAccent;
        drawPixelRect(ctx, mx + 6 + b * 6, my + 21 - bh, 4, bh, col);
      }
    }
  }

  // Pixel keyboard & coffee cup
  drawPixelRect(ctx, dx + 42, dy + 11, 36, 6, "#334155");
  drawPixelRect(ctx, dx + 92, dy + 8, 9, 9, "#e2e8f0");
  drawPixelRect(ctx, dx + 94, dy + 10, 5, 4, "#78350f");
}

export function drawWarRoomTable(
  ctx: CanvasRenderingContext2D,
  roomTheme: any,
  tick: number,
  hasActiveMeeting: boolean
) {
  const tx = 594;
  const ty = 516;
  const tw = 252;
  const th = 96;

  // Table shadow
  drawPixelRect(ctx, tx + 6, ty + th, tw - 6, 12, "rgba(0,0,0,0.45)");

  // Table body & beveled surface
  drawPixelRect(ctx, tx, ty, tw, th, roomTheme.tableEdge);
  drawPixelRect(ctx, tx + 6, ty + 6, tw - 12, th - 20, roomTheme.tableTop);
  drawPixelRect(ctx, tx + 6, ty + th - 16, tw - 12, 4, roomTheme.tableAccent);

  // Center holographic quant map on table
  const hx = tx + 68;
  const hy = ty + 20;
  const hw = 116;
  const hh = 46;
  drawPixelRect(ctx, hx, hy, hw, hh, "#080f1d");
  drawPixelRect(ctx, hx + 2, hy + 2, hw - 4, hh - 4, "#0b1a2a");

  // Animated radar/pulse wave inside War Room table
  const pulseW = hasActiveMeeting ? 8 : 4;
  for (let i = 0; i < 9; i++) {
    const bx = hx + 10 + i * 11;
    const bh = 6 + Math.abs(((tick >> 3) + i * 4) % 24);
    drawPixelRect(
      ctx,
      bx,
      hy + hh - 8 - Math.min(28, bh),
      pulseW,
      Math.min(28, bh),
      i % 2 === 0 ? roomTheme.accent : roomTheme.secondaryAccent
    );
  }

  // Table papers & coffee mugs
  drawPixelRect(ctx, tx + 22, ty + 24, 24, 18, "#e2e8f0");
  drawPixelRect(ctx, tx + 26, ty + 28, 16, 3, "#64748b");
  drawPixelRect(ctx, tx + 26, ty + 34, 12, 3, "#94a3b8");

  drawPixelRect(ctx, tx + tw - 44, ty + 32, 12, 12, "#f8fafc");
  drawPixelRect(ctx, tx + tw - 41, ty + 35, 6, 6, "#78350f");

  // Label plate
  ctx.textAlign = "center";
  ctx.font = "bold 11px 'JetBrains Mono', monospace";
  ctx.fillStyle = "rgba(226, 232, 240, 0.72)";
  ctx.fillText("WAR ROOM • STRATEGY DESK", tx + tw / 2, ty + th + 20);
}
