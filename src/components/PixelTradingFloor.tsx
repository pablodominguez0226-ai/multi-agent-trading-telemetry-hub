import React, { useEffect, useRef } from "react";
import { ROOMS } from "../config/rooms";
import {
  CANVAS_H,
  CANVAS_W,
  CandlePoint,
  WALL_TRIM_BOTTOM,
  drawDeskStation,
  drawPanoramicLedWall,
  drawPixelRect,
  drawRoomBackdrop,
  drawWarRoomTable,
} from "../pixel/environment";
import {
  FacingDir,
  SpriteState,
  getAgentAppearance,
  getAgentSpriteCanvas,
} from "../pixel/sprites";

export interface ChatLogEntry {
  id: string;
  time: string;
  agentId: string;
  agentName: string;
  accent: string;
  tieColor: string;
  text: string;
  tag?: string;
}

interface AgentTelemetry {
  id: string;
  name: string;
  role?: string;
  status?: string;
  thought?: string;
  metric?: string;
  accent?: string;
}

interface PixelTradingFloorProps {
  activeRoom: string;
  roomState: any;
  selectedAgentId: string | null;
  onSelectAgent: (agent: AgentTelemetry | null) => void;
  onEmitChatLog: (entry: ChatLogEntry) => void;
  promoMode: boolean;
  viewMode: "landscape" | "vertical";
}

type MovePhase =
  | "AT_DESK"
  | "WALK_TO_WAR_ROOM"
  | "WAR_ROOM_TALK"
  | "WALK_TO_DESK";

interface SimAgent {
  id: string;
  index: number;
  data: AgentTelemetry;
  deskX: number;
  deskY: number;
  x: number;
  y: number;
  targetX: number;
  targetY: number;
  facing: FacingDir;
  phase: MovePhase;
  spriteState: SpriteState;
  meetingSlot: 0 | 1 | null;
  celebrateUntil: number;
}

interface ActiveMeeting {
  speakerIds: [string, string];
  lines: Array<{ speakerIdx: 0 | 1; shortText: string; fullText: string; tag: string }>;
  turnIdx: number;
  turnStartedAt: number;
  turnDurationMs: number;
  startedAt: number;
}

interface BubbleRect {
  x: number;
  y: number;
  w: number;
  h: number;
  tailX: number;
  tailY: number;
  text: string;
  speakerName: string;
  borderColor: string;
}

const SPRITE_SCALE = 3;
const SPRITE_W = 32 * SPRITE_SCALE; // 96
const SPRITE_H = 48 * SPRITE_SCALE; // 144

const WAR_ROOM_SLOTS: Array<{ x: number; y: number; facing: FacingDir }> = [
  { x: 528, y: 584, facing: "right" },
  { x: 912, y: 584, facing: "left" },
];

function getDeskCoords(index: number, total: number): { x: number; y: number } {
  if (total <= 4) {
    const fourCoords = [
      { x: 204, y: 444 },
      { x: 1236, y: 444 },
      { x: 204, y: 676 },
      { x: 1236, y: 676 },
    ];
    return fourCoords[index] || fourCoords[0];
  }
  const manyCoords = [
    { x: 178, y: 438 },
    { x: 1262, y: 438 },
    { x: 178, y: 588 },
    { x: 1262, y: 588 },
    { x: 178, y: 738 },
    { x: 1262, y: 738 },
    { x: 428, y: 742 },
    { x: 1012, y: 742 },
    { x: 720, y: 754 },
  ];
  return manyCoords[index % manyCoords.length];
}

function truncateBubbleText(raw: string, maxLen = 42): string {
  const clean = String(raw || "").replace(/\s+/g, " ").trim();
  if (!clean) return "Analizando confluencias...";
  if (clean.length <= maxLen) return clean;
  return clean.slice(0, maxLen - 3).trimEnd() + "...";
}

function formatNowTime(): string {
  const d = new Date();
  return d.toTimeString().slice(0, 8);
}

function seedCandles(basePrice: number): CandlePoint[] {
  const base = basePrice > 0 ? basePrice : 1000;
  const vol = Math.max(base * 0.0022, 0.4);
  const out: CandlePoint[] = [];
  let prevClose = base - vol * 2.5;
  for (let i = 0; i < 28; i++) {
    const wave = Math.sin(i * 0.55) * 0.8 + Math.cos(i * 0.27) * 0.6;
    const o = prevClose;
    const c = o + wave * vol * 0.65;
    const h = Math.max(o, c) + (0.35 + ((i * 7) % 5) * 0.12) * vol;
    const l = Math.min(o, c) - (0.35 + ((i * 3) % 5) * 0.12) * vol;
    out.push({ o, h, l, c });
    prevClose = c;
  }
  return out;
}

export default function PixelTradingFloor({
  activeRoom,
  roomState,
  selectedAgentId,
  onSelectAgent,
  onEmitChatLog,
  promoMode,
  viewMode,
}: PixelTradingFloorProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const roomStateRef = useRef<any>(roomState);
  const selectedIdRef = useRef<string | null>(selectedAgentId);
  const promoRef = useRef<boolean>(promoMode);
  const activeRoomRef = useRef<string>(activeRoom);
  const onSelectRef = useRef(onSelectAgent);
  const onLogRef = useRef(onEmitChatLog);

  roomStateRef.current = roomState;
  selectedIdRef.current = selectedAgentId;
  promoRef.current = promoMode;
  activeRoomRef.current = activeRoom;
  onSelectRef.current = onSelectAgent;
  onLogRef.current = onEmitChatLog;

  const simRef = useRef<{
    roomId: string;
    agents: SimAgent[];
    candles: CandlePoint[];
    lastPrice: number;
    meeting: ActiveMeeting | null;
    nextAutoMeetingAt: number;
    prevOpIds: Set<number>;
    prevPendingCount: number;
    prevClosedTrades: number;
    prevShieldActive: boolean;
    prevThoughts: Map<string, string>;
    hoveredAgentId: string | null;
    tick: number;
    lastFrameMs: number;
  }>({
    roomId: activeRoom,
    agents: [],
    candles: seedCandles(Number(roomState?.price || 0)),
    lastPrice: Number(roomState?.price || 0),
    meeting: null,
    nextAutoMeetingAt: performance.now() + 3500,
    prevOpIds: new Set(),
    prevPendingCount: 0,
    prevClosedTrades: 0,
    prevShieldActive: false,
    prevThoughts: new Map(),
    hoveredAgentId: null,
    tick: 0,
    lastFrameMs: performance.now(),
  });

  // Reset simulation smoothly when room changes
  useEffect(() => {
    const sim = simRef.current;
    sim.roomId = activeRoom;
    sim.agents = [];
    sim.meeting = null;
    sim.prevOpIds = new Set();
    sim.prevPendingCount = 0;
    sim.prevClosedTrades = 0;
    sim.prevShieldActive = false;
    sim.prevThoughts = new Map();
    const p = Number(roomStateRef.current?.price || 0);
    sim.candles = seedCandles(p);
    sim.lastPrice = p;
    sim.nextAutoMeetingAt = performance.now() + 2600;
  }, [activeRoom]);

  // Sync incoming telemetry into agent states, candles & real-event War Room triggers
  useEffect(() => {
    const sim = simRef.current;
    const state = roomState;
    if (!state) return;

    const rawAgents: AgentTelemetry[] = Array.isArray(state.agents)
      ? state.agents
      : [];
    const total = rawAgents.length;
    const isSystemPaused = state.system_status === "PAUSED";
    const now = performance.now();

    // Update candles on live price change
    const newPrice = Number(state.price || 0);
    if (newPrice > 0) {
      if (sim.lastPrice <= 0) {
        sim.candles = seedCandles(newPrice);
      } else {
        const last = sim.candles[sim.candles.length - 1];
        if (last) {
          const updated = {
            ...last,
            c: newPrice,
            h: Math.max(last.h, newPrice),
            l: Math.min(last.l, newPrice),
          };
          sim.candles = [...sim.candles.slice(0, -1), updated];
        }
      }
      sim.lastPrice = newPrice;
    }

    // Reconcile SimAgent list
    const existingMap = new Map(sim.agents.map((a) => [a.id, a]));
    const nextAgents: SimAgent[] = rawAgents.map((ag, idx) => {
      const desk = getDeskCoords(idx, total);
      const prev = existingMap.get(ag.id);
      const isShield = ag.status === "shield_active";
      if (prev) {
        prev.index = idx;
        prev.data = ag;
        prev.deskX = desk.x;
        prev.deskY = desk.y;
        if (isShield) {
          prev.celebrateUntil = Math.max(prev.celebrateUntil, now + 6000);
        }
        return prev;
      }
      return {
        id: ag.id,
        index: idx,
        data: ag,
        deskX: desk.x,
        deskY: desk.y,
        x: desk.x,
        y: desk.y,
        targetX: desk.x,
        targetY: desk.y,
        facing: desk.x < CANVAS_W / 2 ? "right" : "left",
        phase: "AT_DESK",
        spriteState: isSystemPaused || ag.status === "paused" ? "paused" : "typing",
        meetingSlot: null,
        celebrateUntil: isShield ? now + 6000 : 0,
      };
    });
    sim.agents = nextAgents;

    // Emit live telemetry thought changes to Bitácora de Sala
    for (const ag of rawAgents) {
      const thought = String(ag.thought || "").trim();
      const prevThought = sim.prevThoughts.get(ag.id);
      if (thought && thought !== prevThought) {
        sim.prevThoughts.set(ag.id, thought);
        const idx = nextAgents.findIndex((x) => x.id === ag.id);
        const app = getAgentAppearance(ag.id, Math.max(0, idx));
        onLogRef.current({
          id: `${ag.id}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
          time: formatNowTime(),
          agentId: ag.id,
          agentName: ag.name,
          accent: ag.accent || app.tie.main,
          tieColor: app.tie.main,
          text: thought,
          tag: ag.status === "shield_active" ? "SHIELD" : "TELEMETRIA",
        });
      }
    }

    // Detect real trading events for War Room huddle
    const ops: any[] = Array.isArray(state.operations) ? state.operations : [];
    const currentOpIds = new Set(ops.map((o) => Number(o.id)));
    const pendingCount = Number(state.metrics?.pending_count || 0);
    const closedTrades = Number(state.metrics?.total_trades || 0);
    const shieldNow =
      rawAgents.some((a) => a.status === "shield_active") ||
      ops.some((o) => Boolean(o.profit_lock_active));

    let eventTrigger: { tag: string; aMsg: string; bMsg: string } | null = null;

    if (sim.prevOpIds.size > 0) {
      for (const op of ops) {
        if (!sim.prevOpIds.has(Number(op.id))) {
          eventTrigger = {
            tag: "SETUP LIMIT",
            aMsg: `Nuevo setup ${op.symbol} ${op.order_type}`,
            bMsg: `Score ${op.score || "--"} | R:R 1:${Number(op.rr_ratio || 1.65).toFixed(2)}`,
          };
          break;
        }
      }
    }

    if (!eventTrigger && !sim.prevShieldActive && shieldNow) {
      eventTrigger = {
        tag: "PROFIT-LOCK",
        aMsg: "Profit-Lock activo! SL blindado",
        bMsg: "Riesgo cubierto >45% hacia TP",
      };
      for (const ag of sim.agents) {
        ag.celebrateUntil = now + 7500;
      }
    }

    if (!eventTrigger && sim.prevClosedTrades > 0 && closedTrades > sim.prevClosedTrades) {
      const won = Number(state.metrics?.net_pnl_usd || 0) >= 0;
      eventTrigger = {
        tag: won ? "TRADE WON" : "CIERRE",
        aMsg: won ? "Operacion WON! +PnL en sala" : "Cierre ejecutado, revisando R:R",
        bMsg: `WR ${Number(state.metrics?.win_rate_pct ?? state.metrics?.win_rate ?? 0).toFixed(1)}% actualizado`,
      };
      if (won) {
        for (const ag of sim.agents) {
          ag.celebrateUntil = now + 6500;
        }
      }
    }

    if (!eventTrigger && sim.prevPendingCount > 0 && pendingCount > sim.prevPendingCount) {
      eventTrigger = {
        tag: "LIMIT",
        aMsg: `${pendingCount} ordenes LIMIT en libro`,
        bMsg: "Sincronizando cola con puente MT5",
      };
    }

    sim.prevOpIds = currentOpIds;
    sim.prevPendingCount = pendingCount;
    sim.prevClosedTrades = closedTrades;
    sim.prevShieldActive = shieldNow;

    if (eventTrigger && !isSystemPaused && sim.agents.length >= 2) {
      startWarRoomMeeting(sim, eventTrigger.tag, eventTrigger.aMsg, eventTrigger.bMsg, now);
    }
  }, [roomState]);

  function startWarRoomMeeting(
    sim: typeof simRef.current,
    tag: string,
    customA?: string,
    customB?: string,
    now = performance.now()
  ) {
    if (sim.agents.length < 2) return;
    // Reset any current meeting participants first
    for (const a of sim.agents) {
      if (a.phase === "WAR_ROOM_TALK" || a.phase === "WALK_TO_WAR_ROOM") {
        a.phase = "WALK_TO_DESK";
        a.targetX = a.deskX;
        a.targetY = a.deskY;
        a.meetingSlot = null;
      }
    }

    const offset = (Math.floor(now / 7000) + sim.tick) % sim.agents.length;
    const agA = sim.agents[offset];
    const agB = sim.agents[(offset + 1) % sim.agents.length];

    agA.phase = "WALK_TO_WAR_ROOM";
    agA.meetingSlot = 0;
    agA.targetX = WAR_ROOM_SLOTS[0].x;
    agA.targetY = WAR_ROOM_SLOTS[0].y;

    agB.phase = "WALK_TO_WAR_ROOM";
    agB.meetingSlot = 1;
    agB.targetX = WAR_ROOM_SLOTS[1].x;
    agB.targetY = WAR_ROOM_SLOTS[1].y;

    const fullA = customA || agA.data.thought || "Revisando liquidez y estructura.";
    const fullB = customB || agB.data.thought || "Confirmando sesgo y gestion de riesgo.";
    const m = roomStateRef.current?.metrics || {};
    const summaryLine = `R:R 1:${Number(m.rr_ratio || 1.65).toFixed(2)} | WR ${Number(
      m.win_rate_pct ?? m.win_rate ?? 0
    ).toFixed(1)}%`;

    sim.meeting = {
      speakerIds: [agA.id, agB.id],
      lines: [
        { speakerIdx: 0, shortText: truncateBubbleText(fullA, 42), fullText: fullA, tag },
        { speakerIdx: 1, shortText: truncateBubbleText(fullB, 42), fullText: fullB, tag },
        {
          speakerIdx: 0,
          shortText: truncateBubbleText(summaryLine, 42),
          fullText: `${summaryLine} — ${agA.data.metric || "Confluencia OK"}`,
          tag: "WAR ROOM",
        },
      ],
      turnIdx: 0,
      turnStartedAt: 0,
      turnDurationMs: 3200,
      startedAt: now,
    };
  }

  // Main 60 FPS Canvas 2D Loop
  useEffect(() => {
    let rafId = 0;

    const loop = (now: number) => {
      const canvas = canvasRef.current;
      if (!canvas) {
        rafId = requestAnimationFrame(loop);
        return;
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        rafId = requestAnimationFrame(loop);
        return;
      }
      ctx.imageSmoothingEnabled = false;

      const sim = simRef.current;
      const dt = Math.min(0.05, Math.max(0.001, (now - sim.lastFrameMs) / 1000));
      sim.lastFrameMs = now;
      sim.tick += 1;

      const state = roomStateRef.current;
      const roomTheme = ROOMS[activeRoomRef.current] || ROOMS.btc;
      const isSystemPaused = state?.system_status === "PAUSED";

      // Subtle animated candle micro-step every ~1.8s when ACTIVE
      if (!isSystemPaused && sim.tick % 108 === 0 && sim.candles.length > 0) {
        const prev = sim.candles[sim.candles.length - 1];
        const base = sim.lastPrice > 0 ? sim.lastPrice : prev.c;
        const stepVol = Math.max(base * 0.0008, 0.2);
        const dir = Math.sin(sim.tick * 0.07) >= 0 ? 1 : -1;
        const nextO = prev.c;
        const nextC = nextO + dir * stepVol * (0.4 + ((sim.tick % 5) * 0.15));
        const nextH = Math.max(nextO, nextC) + stepVol * 0.45;
        const nextL = Math.min(nextO, nextC) - stepVol * 0.45;
        sim.candles = [...sim.candles.slice(1), { o: nextO, h: nextH, l: nextL, c: nextC }];
      }

      // Autonomous periodic War Room huddle when active
      if (
        !isSystemPaused &&
        !sim.meeting &&
        sim.agents.length >= 2 &&
        now >= sim.nextAutoMeetingAt
      ) {
        startWarRoomMeeting(sim, "WAR ROOM", undefined, undefined, now);
        sim.nextAutoMeetingAt = now + 18000;
      }

      // Cancel meeting if paused
      if (isSystemPaused && sim.meeting) {
        sim.meeting = null;
        for (const ag of sim.agents) {
          ag.phase = "WALK_TO_DESK";
          ag.targetX = ag.deskX;
          ag.targetY = ag.deskY;
          ag.meetingSlot = null;
        }
      }

      // Update agent movement & state machine
      const speedPxPerSec = 138;
      for (const ag of sim.agents) {
        const agPaused = isSystemPaused || ag.data.status === "paused";

        if (agPaused && ag.phase === "AT_DESK") {
          ag.spriteState = "paused";
          ag.facing = ag.deskX < CANVAS_W / 2 ? "right" : "left";
          continue;
        }

        if (ag.phase === "WALK_TO_WAR_ROOM" || ag.phase === "WALK_TO_DESK") {
          const dx = ag.targetX - ag.x;
          const dy = ag.targetY - ag.y;
          const dist = Math.hypot(dx, dy);
          if (dist <= 4) {
            ag.x = ag.targetX;
            ag.y = ag.targetY;
            if (ag.phase === "WALK_TO_WAR_ROOM" && ag.meetingSlot !== null) {
              ag.phase = "WAR_ROOM_TALK";
              ag.facing = WAR_ROOM_SLOTS[ag.meetingSlot].facing;
              ag.spriteState =
                now < ag.celebrateUntil || ag.data.status === "shield_active"
                  ? "celebrating"
                  : "pointing";
            } else {
              ag.phase = "AT_DESK";
              ag.meetingSlot = null;
              ag.facing = ag.deskX < CANVAS_W / 2 ? "right" : "left";
              ag.spriteState = agPaused
                ? "paused"
                : now < ag.celebrateUntil || ag.data.status === "shield_active"
                ? "celebrating"
                : "typing";
            }
          } else {
            const step = Math.min(dist, speedPxPerSec * dt);
            ag.x += (dx / dist) * step;
            ag.y += (dy / dist) * step;
            if (Math.abs(dx) > 2) {
              ag.facing = dx >= 0 ? "right" : "left";
            }
            ag.spriteState = "walking";
          }
        } else if (ag.phase === "WAR_ROOM_TALK") {
          if (ag.meetingSlot !== null) {
            ag.facing = WAR_ROOM_SLOTS[ag.meetingSlot].facing;
          }
          ag.spriteState =
            now < ag.celebrateUntil || ag.data.status === "shield_active"
              ? "celebrating"
              : "pointing";
        } else {
          // AT_DESK
          ag.x = ag.deskX;
          ag.y = ag.deskY;
          ag.facing = ag.deskX < CANVAS_W / 2 ? "right" : "left";
          ag.spriteState = agPaused
            ? "paused"
            : now < ag.celebrateUntil || ag.data.status === "shield_active"
            ? "celebrating"
            : "typing";
        }
      }

      // Advance War Room conversation turns
      let activeBubbleAgent: SimAgent | null = null;
      let activeBubbleText = "";

      if (sim.meeting) {
        const [idA, idB] = sim.meeting.speakerIds;
        const agA = sim.agents.find((a) => a.id === idA);
        const agB = sim.agents.find((a) => a.id === idB);
        if (!agA || !agB) {
          sim.meeting = null;
        } else {
          const bothArrived =
            agA.phase === "WAR_ROOM_TALK" && agB.phase === "WAR_ROOM_TALK";
          if (bothArrived) {
            if (sim.meeting.turnStartedAt === 0) {
              sim.meeting.turnStartedAt = now;
              const firstLine = sim.meeting.lines[0];
              const speaker = firstLine.speakerIdx === 0 ? agA : agB;
              const app = getAgentAppearance(speaker.id, speaker.index);
              onLogRef.current({
                id: `wr-${speaker.id}-${Math.round(now)}`,
                time: formatNowTime(),
                agentId: speaker.id,
                agentName: speaker.data.name,
                accent: speaker.data.accent || app.tie.main,
                tieColor: app.tie.main,
                text: firstLine.fullText,
                tag: firstLine.tag,
              });
            }

            const elapsedTurn = now - sim.meeting.turnStartedAt;
            if (elapsedTurn >= sim.meeting.turnDurationMs) {
              sim.meeting.turnIdx += 1;
              if (sim.meeting.turnIdx >= sim.meeting.lines.length) {
                // End meeting -> walk back to desks
                agA.phase = "WALK_TO_DESK";
                agA.targetX = agA.deskX;
                agA.targetY = agA.deskY;
                agA.meetingSlot = null;

                agB.phase = "WALK_TO_DESK";
                agB.targetX = agB.deskX;
                agB.targetY = agB.deskY;
                agB.meetingSlot = null;

                sim.meeting = null;
                sim.nextAutoMeetingAt = now + 15000;
              } else {
                sim.meeting.turnStartedAt = now;
                const line = sim.meeting.lines[sim.meeting.turnIdx];
                const speaker = line.speakerIdx === 0 ? agA : agB;
                const app = getAgentAppearance(speaker.id, speaker.index);
                onLogRef.current({
                  id: `wr-${speaker.id}-${sim.meeting.turnIdx}-${Math.round(now)}`,
                  time: formatNowTime(),
                  agentId: speaker.id,
                  agentName: speaker.data.name,
                  accent: speaker.data.accent || app.tie.main,
                  tieColor: app.tie.main,
                  text: line.fullText,
                  tag: line.tag,
                });
              }
            }

            if (sim.meeting) {
              const currLine = sim.meeting.lines[sim.meeting.turnIdx];
              activeBubbleAgent = currLine.speakerIdx === 0 ? agA : agB;
              activeBubbleText = currLine.shortText;
            }
          }
        }
      }

      // --- RENDER FRAME ---
      drawRoomBackdrop(ctx, roomTheme, sim.tick);
      drawPanoramicLedWall(
        ctx,
        roomTheme,
        state,
        sim.candles,
        sim.tick,
        promoRef.current
      );

      // Draw Desks & Agents sorted by Y (painter's algorithm)
      const renderables: Array<{ y: number; draw: () => void }> = [];

      for (const ag of sim.agents) {
        renderables.push({
          y: ag.deskY - 14,
          draw: () =>
            drawDeskStation(
              ctx,
              ag.deskX,
              ag.deskY,
              roomTheme,
              isSystemPaused || ag.data.status === "paused",
              sim.tick,
              ag.index + 1
            ),
        });
      }

      renderables.push({
        y: 590,
        draw: () =>
          drawWarRoomTable(ctx, roomTheme, sim.tick, Boolean(sim.meeting)),
      });

      const animFrame = Math.floor(sim.tick / 10) % 4;
      for (const ag of sim.agents) {
        renderables.push({
          y: ag.y,
          draw: () => {
            const { canvas: spr, appearance } = getAgentSpriteCanvas(
              ag.id,
              ag.index,
              ag.spriteState,
              animFrame,
              ag.facing
            );
            const drawX = Math.round(ag.x - SPRITE_W / 2);
            const drawY = Math.round(ag.y - SPRITE_H);

            const isSelected = selectedIdRef.current === ag.id;
            const isHovered = sim.hoveredAgentId === ag.id;
            if (isSelected || isHovered) {
              drawPixelRect(
                ctx,
                drawX + 6,
                ag.y - 12,
                SPRITE_W - 12,
                14,
                isSelected ? "rgba(56, 189, 248, 0.35)" : "rgba(255,255,255,0.16)"
              );
              drawPixelRect(
                ctx,
                drawX + 6,
                ag.y - 12,
                SPRITE_W - 12,
                2,
                isSelected ? "#38bdf8" : "#cbd5e1"
              );
            }

            ctx.drawImage(
              spr,
              0,
              0,
              32,
              48,
              drawX,
              drawY,
              SPRITE_W,
              SPRITE_H
            );

            // Zzz animated pixel overlay when PAUSED (strictly below LED wall)
            if (ag.spriteState === "paused") {
              const floatOffset = (Math.floor(sim.tick / 14) % 4) * 4;
              const zy = Math.max(WALL_TRIM_BOTTOM + 14, drawY - 6 - floatOffset);
              ctx.textAlign = "left";
              ctx.font = "bold 14px 'JetBrains Mono', monospace";
              ctx.fillStyle = "#93c5fd";
              ctx.fillText("Zzz", drawX + SPRITE_W - 22, zy);
            }

            // Crisp Nameplate under feet
            const label = ag.data.name;
            ctx.font = "bold 11px 'JetBrains Mono', monospace";
            const textW = ctx.measureText(label).width;
            const pillW = Math.ceil(textW + 18);
            const pillX = Math.round(ag.x - pillW / 2);
            const pillY = Math.round(ag.y + 4);
            drawPixelRect(ctx, pillX, pillY, pillW, 17, "rgba(7, 10, 18, 0.88)");
            drawPixelRect(
              ctx,
              pillX,
              pillY,
              pillW,
              2,
              isSelected ? "#38bdf8" : appearance.tie.main
            );
            // Tiny tie color swatch inside nameplate
            drawPixelRect(ctx, pillX + 4, pillY + 6, 5, 6, appearance.tie.main);
            ctx.textAlign = "left";
            ctx.textBaseline = "middle";
            ctx.fillStyle = isSelected ? "#7dd3fc" : "#e2e8f0";
            ctx.fillText(label, pillX + 12, pillY + 10);
          },
        });
      }

      renderables.sort((a, b) => a.y - b.y);
      for (const r of renderables) {
        r.draw();
      }

      // Collect and draw Speech Bubbles (strictly below LED Wall & non-overlapping)
      const bubbles: BubbleRect[] = [];
      if (activeBubbleAgent && activeBubbleText) {
        const app = getAgentAppearance(activeBubbleAgent.id, activeBubbleAgent.index);
        bubbles.push(
          buildBubbleRect(
            ctx,
            activeBubbleAgent,
            activeBubbleText,
            activeBubbleAgent.data.accent || app.tie.main
          )
        );
      } else if (!isSystemPaused && sim.agents.length > 0 && !sim.meeting) {
        // Subtle ambient desk bubble for one rotating analyst every ~6s
        const rotIdx = Math.floor(sim.tick / 360) % sim.agents.length;
        const phaseInCycle = sim.tick % 360;
        const ag = sim.agents[rotIdx];
        if (ag && phaseInCycle < 190 && ag.phase === "AT_DESK") {
          const app = getAgentAppearance(ag.id, ag.index);
          const snippet = truncateBubbleText(
            ag.data.thought || ag.data.metric || "Monitoreando mercado",
            42
          );
          bubbles.push(
            buildBubbleRect(ctx, ag, snippet, ag.data.accent || app.tie.main)
          );
        }
      }

      resolveBubbleOverlaps(bubbles);
      for (const b of bubbles) {
        drawSpeechBubble(ctx, b);
      }

      // Promo Mode clean stamp at bottom-left of floor
      if (promoRef.current) {
        drawPixelRect(ctx, 20, CANVAS_H - 38, 224, 24, "rgba(7, 10, 18, 0.86)");
        drawPixelRect(ctx, 20, CANVAS_H - 38, 224, 2, "#fbbf24");
        drawPixelRect(ctx, 28, CANVAS_H - 29, 7, 7, "#ef4444");
        ctx.textAlign = "left";
        ctx.textBaseline = "middle";
        ctx.font = "bold 12px 'JetBrains Mono', monospace";
        ctx.fillStyle = "#fde68a";
        ctx.fillText("LIVE AI QUANT FLOOR", 42, CANVAS_H - 25);
      }

      rafId = requestAnimationFrame(loop);
    };

    rafId = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(rafId);
  }, []);

  function buildBubbleRect(
    ctx: CanvasRenderingContext2D,
    agent: SimAgent,
    rawText: string,
    borderColor: string
  ): BubbleRect {
    const text = truncateBubbleText(rawText, 42);
    ctx.font = "bold 12px 'JetBrains Mono', monospace";
    const textW = ctx.measureText(text).width;
    const w = Math.max(140, Math.min(344, Math.ceil(textW + 26)));
    const h = 36;
    const headY = agent.y - SPRITE_H;

    let bx = Math.round(agent.x - w / 2);
    let by = Math.round(headY - h - 14);

    // Strictly keep bubbles below the LED Wall!
    const minBubbleY = WALL_TRIM_BOTTOM + 6;
    if (by < minBubbleY) {
      by = minBubbleY;
      // Shift horizontally beside the head if vertically clamped near top row
      if (agent.x < CANVAS_W / 2) {
        bx = Math.round(agent.x + SPRITE_W / 2 + 8);
      } else {
        bx = Math.round(agent.x - SPRITE_W / 2 - w - 8);
      }
    }

    bx = Math.max(14, Math.min(CANVAS_W - w - 14, bx));
    const tailX = Math.max(bx + 14, Math.min(bx + w - 14, Math.round(agent.x)));
    const tailY = by + h;

    return {
      x: bx,
      y: by,
      w,
      h,
      tailX,
      tailY,
      text,
      speakerName: agent.data.name,
      borderColor,
    };
  }

  function resolveBubbleOverlaps(bubbles: BubbleRect[]) {
    for (let i = 1; i < bubbles.length; i++) {
      const a = bubbles[i - 1];
      const b = bubbles[i];
      const overlapX = a.x < b.x + b.w + 8 && a.x + a.w + 8 > b.x;
      const overlapY = a.y < b.y + b.h + 8 && a.y + a.h + 8 > b.y;
      if (overlapX && overlapY) {
        b.y = Math.max(WALL_TRIM_BOTTOM + 6, a.y + a.h + 12);
      }
    }
  }

  function drawSpeechBubble(ctx: CanvasRenderingContext2D, b: BubbleRect) {
    // Drop shadow
    drawPixelRect(ctx, b.x + 3, b.y + 3, b.w, b.h, "rgba(0,0,0,0.55)");
    // Dark crisp panel + 2px pixel border
    drawPixelRect(ctx, b.x, b.y, b.w, b.h, b.borderColor);
    drawPixelRect(ctx, b.x + 2, b.y + 2, b.w - 4, b.h - 4, "#0b1120");

    // Pixel tail pointing toward speaker
    drawPixelRect(ctx, b.tailX - 5, b.tailY - 2, 10, 4, "#0b1120");
    drawPixelRect(ctx, b.tailX - 6, b.tailY, 2, 4, b.borderColor);
    drawPixelRect(ctx, b.tailX + 4, b.tailY, 2, 4, b.borderColor);
    drawPixelRect(ctx, b.tailX - 4, b.tailY + 2, 8, 4, "#0b1120");
    drawPixelRect(ctx, b.tailX - 3, b.tailY + 6, 6, 2, b.borderColor);

    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = "bold 12px 'JetBrains Mono', monospace";
    ctx.fillStyle = "#f8fafc";
    ctx.fillText(b.text, b.x + b.w / 2, b.y + b.h / 2 + 1);
  }

  function mapClientToLogical(clientX: number, clientY: number) {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    const scaleX = CANVAS_W / rect.width;
    const scaleY = CANVAS_H / rect.height;
    return {
      x: (clientX - rect.left) * scaleX,
      y: (clientY - rect.top) * scaleY,
    };
  }

  function hitTestAgent(lx: number, ly: number): SimAgent | null {
    const sorted = [...simRef.current.agents].sort((a, b) => b.y - a.y);
    for (const ag of sorted) {
      const left = ag.x - SPRITE_W / 2;
      const top = ag.y - SPRITE_H;
      if (
        lx >= left - 6 &&
        lx <= left + SPRITE_W + 6 &&
        ly >= top - 4 &&
        ly <= ag.y + 20
      ) {
        return ag;
      }
    }
    return null;
  }

  const handleCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const pt = mapClientToLogical(e.clientX, e.clientY);
    if (!pt) return;
    const hit = hitTestAgent(pt.x, pt.y);
    onSelectRef.current(hit ? hit.data : null);
  };

  const handleCanvasMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const pt = mapClientToLogical(e.clientX, e.clientY);
    if (!pt) return;
    const hit = hitTestAgent(pt.x, pt.y);
    simRef.current.hoveredAgentId = hit ? hit.id : null;
  };

  return (
    <div
      className={`relative flex h-full w-full items-center justify-center overflow-hidden bg-[#06080f] ${
        viewMode === "vertical" ? "p-2" : "p-2 lg:p-3"
      }`}
    >
      <div
        className={`relative flex items-center justify-center border-2 border-slate-800/90 bg-[#070b14] shadow-[0_0_40px_rgba(0,0,0,0.75)] ${
          viewMode === "vertical" ? "w-full aspect-video" : "h-full w-full max-h-full"
        }`}
      >
        <canvas
          ref={canvasRef}
          width={CANVAS_W}
          height={CANVAS_H}
          onClick={handleCanvasClick}
          onMouseMove={handleCanvasMove}
          onMouseLeave={() => {
            simRef.current.hoveredAgentId = null;
          }}
          className="h-full w-full cursor-pointer object-contain"
          style={{ imageRendering: "pixelated" }}
        />
      </div>
    </div>
  );
}
