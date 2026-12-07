import { Crosshair, Minus, Plus, X } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { BotAgent, BotId, HubSnapshot } from '../types';
import {
  BRIDGE_EXCLUSIVE_SLOTS,
  BRIDGE_HDMI_SCREEN,
  PALETTE,
  ROOM_CONFIGS,
  WORLD_H,
  WORLD_W,
  buildOfficeWaypoints,
  getRoomAgents,
  resolveAgentVisualState,
  type AgentVisualState,
  type InteractiveObject,
  type Rect,
  type RoomId,
} from './layout';
import {
  drawFloorAndWallsLayer,
  drawFurnitureAndScreensLayer,
  drawScreenNameplate,
  drawScreenSpeechBubble,
  drawSignalPulses,
  drawWorkstationDesk,
  findHoveredObject,
  getObjectTooltipLines,
  resolveScreenBubbleCollisions,
  type ScreenSpeechBubble,
  type SignalPulse,
} from './renderer';
import { getAgentSprite, type FacingDir, type SpriteState } from './sprites';

export interface ChatFeedItem {
  id: string;
  time: string;
  bot: BotId;
  agentId: string;
  agentName: string;
  accent: string;
  text: string;
  tag: string;
}

export type DrawerMode = 'none' | 'summary' | 'orders' | 'chat' | 'logs' | 'orchestrator';

interface VirtualOfficeCanvasProps {
  snapshot: HubSnapshot | null;
  selectedBot: BotId | 'all';
  selectedAgentId: string | null;
  activeDrawer: DrawerMode;
  onSelectBot: (target: BotId | 'all') => void;
  onSelectAgent: (botId: BotId, agentId: string | null) => void;
  onOpenLogsForBot: (botId: BotId) => void;
  onOpenMt5Queue: () => void;
  onOpenOrchestrator: () => void;
  onEmitChat: (entry: ChatFeedItem) => void;
}

type MovePhase =
  | 'AT_DESK'
  | 'WALK_TO_DISPATCH'
  | 'DISPATCH_AT_SCREEN'
  | 'WALK_TO_MEETING'
  | 'MEETING_TALK'
  | 'WALK_TO_DESK';

interface SimAgent {
  key: string;
  botId: BotId;
  index: number;
  data: BotAgent;
  visualState: AgentVisualState;
  deskX: number;
  deskY: number;
  x: number;
  y: number;
  waypoints: Array<{ x: number; y: number }>;
  facing: FacingDir;
  phase: MovePhase;
  spriteState: SpriteState;
  nextDispatchAt: number;
  phaseUntil: number;
  lastPulseAt: number;
  bridgeSlotIdx: number | null;
  lastSignalChangeAt: number;
}

const SPRITE_W = 32;
const SPRITE_H = 48;

function nowClock(): string {
  return new Date().toTimeString().slice(0, 8);
}

function truncateText(raw: string, maxLen: number): string {
  const clean = String(raw || '').replace(/\s+/g, ' ').trim();
  if (!clean) return 'Monitoreando flujo...';
  return clean.length <= maxLen ? clean : `${clean.slice(0, maxLen - 1)}…`;
}

function wrapTextLines(raw: string, maxCharsPerLine = 44): string[] {
  const clean = String(raw || '').replace(/\s+/g, ' ').trim();
  if (!clean) return ['Monitoreando flujo...'];
  const words = clean.split(' ');
  const lines: string[] = [];
  let cur = '';
  for (const w of words) {
    if (!cur) {
      cur = w;
    } else if (cur.length + 1 + w.length <= maxCharsPerLine) {
      cur += ` ${w}`;
    } else {
      lines.push(cur);
      cur = w;
    }
  }
  if (cur) lines.push(cur);
  return lines.slice(0, 4);
}

export function VirtualOfficeCanvas({
  snapshot,
  selectedBot,
  selectedAgentId,
  activeDrawer,
  onSelectBot,
  onSelectAgent,
  onOpenLogsForBot,
  onOpenMt5Queue,
  onOpenOrchestrator,
  onEmitChat,
}: VirtualOfficeCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const snapshotRef = useRef(snapshot);
  const selectedBotRef = useRef(selectedBot);
  const selectedAgentIdRef = useRef(selectedAgentId);
  const activeDrawerRef = useRef(activeDrawer);

  const onSelectBotRef = useRef(onSelectBot);
  const onSelectAgentRef = useRef(onSelectAgent);
  const onOpenLogsRef = useRef(onOpenLogsForBot);
  const onOpenMt5Ref = useRef(onOpenMt5Queue);
  const onOpenOrchestratorRef = useRef(onOpenOrchestrator);
  const onEmitChatRef = useRef(onEmitChat);

  snapshotRef.current = snapshot;
  selectedBotRef.current = selectedBot;
  selectedAgentIdRef.current = selectedAgentId;
  activeDrawerRef.current = activeDrawer;

  onSelectBotRef.current = onSelectBot;
  onSelectAgentRef.current = onSelectAgent;
  onOpenLogsRef.current = onOpenLogsForBot;
  onOpenMt5Ref.current = onOpenMt5Queue;
  onOpenOrchestratorRef.current = onOpenOrchestrator;
  onEmitChatRef.current = onEmitChat;

  const [tooltip, setTooltip] = useState<{
    x: number;
    y: number;
    title: string;
    subtitle: string;
    detail: string;
  } | null>(null);
  const [pinnedCard, setPinnedCard] = useState<{
    title: string;
    subtitle: string;
    detail: string;
  } | null>(null);
  const [cursorPointer, setCursorPointer] = useState(false);
  const [manualCam, setManualCam] = useState(false);

  const pointersRef = useRef<Map<number, { x: number; y: number }>>(new Map());
  const pinchStartDistRef = useRef<number | null>(null);
  const pinchStartZoomRef = useRef<number>(1);
  const dragMovedRef = useRef<boolean>(false);

  const simRef = useRef<{
    agents: SimAgent[];
    pulses: SignalPulse[];
    prevDialogues: Map<string, string>;
    prevStatuses: Map<string, string>;
    prevOrderKeys: Set<string>;
    seededOrders: boolean;
    hoveredRoom: RoomId | null;
    hoveredObject: InteractiveObject | null;
    hoveredAgentKey: string | null;
    nextMeetingAt: number;
    camX: number;
    camY: number;
    camZoom: number;
    userOverrideCam: boolean;
    viewW: number;
    viewH: number;
    tick: number;
    lastFrameMs: number;
  }>({
    agents: [],
    pulses: [],
    prevDialogues: new Map(),
    prevStatuses: new Map(),
    prevOrderKeys: new Set(),
    seededOrders: false,
    hoveredRoom: null,
    hoveredObject: null,
    hoveredAgentKey: null,
    nextMeetingAt: performance.now() + 4500,
    camX: WORLD_W / 2,
    camY: WORLD_H / 2,
    camZoom: 1.0,
    userOverrideCam: false,
    viewW: 1280,
    viewH: 800,
    tick: 0,
    lastFrameMs: performance.now(),
  });

  useEffect(() => {
    simRef.current.userOverrideCam = false;
    setManualCam(false);
  }, [selectedBot, activeDrawer]);

  const handleCenterView = useCallback(() => {
    simRef.current.userOverrideCam = false;
    setManualCam(false);
  }, []);

  const handleStepZoom = useCallback((factor: number) => {
    const sim = simRef.current;
    sim.userOverrideCam = true;
    setManualCam(true);
    sim.camZoom = Math.max(0.42, Math.min(3.0, sim.camZoom * factor));
  }, []);

  // Sync WebSocket snapshot into SimAgents & emit real-time chat events
  useEffect(() => {
    if (!snapshot) return;
    const sim = simRef.current;
    const now = performance.now();

    const prevMap = new Map(sim.agents.map((a) => [a.key, a]));
    const nextAgents: SimAgent[] = [];

    (['oro', 'btc', 'deriv'] as BotId[]).forEach((botId) => {
      const bot = snapshot.bots[botId];
      if (!bot) return;
      const room = ROOM_CONFIGS[botId];
      const roomAgents = getRoomAgents(bot);

      roomAgents.forEach((ag, idx) => {
        const key = `${botId}:${ag.agent_id || idx}`;
        const desk = room.desks[idx % room.desks.length];
        const vState = resolveAgentVisualState(ag, bot);
        const dialogue = (ag.dialogue || '').trim();
        const prevDlg = sim.prevDialogues.get(key);
        const prevSt = sim.prevStatuses.get(key);
        let changedNow = false;

        if (dialogue && dialogue !== prevDlg) {
          sim.prevDialogues.set(key, dialogue);
          changedNow = true;
          onEmitChatRef.current({
            id: `${key}-${Date.now()}-${idx}`,
            time: nowClock(),
            bot: botId,
            agentId: ag.agent_id,
            agentName: ag.display_name,
            accent: room.accent,
            text: dialogue,
            tag: vState === 'EXECUTING' ? 'SEÑAL' : vState === 'OFFLINE' ? 'OFFLINE' : 'ESTADO',
          });
        } else if (prevSt && prevSt !== vState) {
          changedNow = true;
          onEmitChatRef.current({
            id: `${key}-st-${Date.now()}`,
            time: nowClock(),
            bot: botId,
            agentId: ag.agent_id,
            agentName: ag.display_name,
            accent: room.accent,
            text: `Cambio de estado -> ${vState}${ag.metric ? ` (${ag.metric})` : ''}`,
            tag: vState,
          });
        }
        sim.prevStatuses.set(key, vState);

        const existing = prevMap.get(key);
        if (existing) {
          existing.index = idx;
          existing.data = ag;
          existing.visualState = vState;
          existing.deskX = desk.x;
          existing.deskY = desk.y;
          if (changedNow || vState === 'EXECUTING') {
            existing.lastSignalChangeAt = now;
          }
          nextAgents.push(existing);
        } else {
          nextAgents.push({
            key,
            botId,
            index: idx,
            data: ag,
            visualState: vState,
            deskX: desk.x,
            deskY: desk.y,
            x: desk.x,
            y: desk.y,
            waypoints: [],
            facing: desk.x < WORLD_W / 2 ? 'right' : 'left',
            phase: 'AT_DESK',
            spriteState: vState === 'OFFLINE' ? 'paused' : 'typing',
            nextDispatchAt: now + 1800 + idx * 2400,
            phaseUntil: 0,
            lastPulseAt: 0,
            bridgeSlotIdx: null,
            lastSignalChangeAt: now,
          });
        }
      });
    });

    sim.agents = nextAgents;

    const orders = snapshot.all_orders || [];
    const currentOrderKeys = new Set(orders.map((o) => `${o.bot}:${o.id}:${o.status}`));
    if (sim.seededOrders) {
      for (const o of orders.slice(0, 8)) {
        const okKey = `${o.bot}:${o.id}:${o.status}`;
        if (!sim.prevOrderKeys.has(okKey)) {
          const room = ROOM_CONFIGS[o.bot];
          onEmitChatRef.current({
            id: `ord-${okKey}-${Date.now()}`,
            time: nowClock(),
            bot: o.bot,
            agentId: 'mt5',
            agentName: `MT5 ${o.bot.toUpperCase()}`,
            accent: room.accent,
            text: `${o.action} ${o.symbol} ${o.side} @ ${o.entry_price > 0 ? o.entry_price.toFixed(2) : '--'} [${o.status}]${o.ticket ? ` #${o.ticket}` : ''}`,
            tag: 'MT5',
          });
        }
      }
    }
    sim.seededOrders = true;
    sim.prevOrderKeys = currentOrderKeys;
  }, [snapshot]);

  // High-DPI ResizeObserver
  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return;

    const updateSize = () => {
      const rect = container.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
      canvas.width = Math.max(1, Math.floor(rect.width * dpr));
      canvas.height = Math.max(1, Math.floor(rect.height * dpr));
      simRef.current.viewW = rect.width;
      simRef.current.viewH = rect.height;
    };

    updateSize();
    const ro = new ResizeObserver(updateSize);
    ro.observe(container);
    window.addEventListener('resize', updateSize);
    return () => {
      ro.disconnect();
      window.removeEventListener('resize', updateSize);
    };
  }, []);

  // Main 60fps simulation & strict 5-layer render loop
  useEffect(() => {
    let rafId = 0;

    const fitToViewport = (
      sel: BotId | 'all',
      viewW: number,
      viewH: number,
      drawer: DrawerMode
    ): { x: number; y: number; zoom: number } => {
      const isMobile = viewW < 768;
      const safeLeft = 12;
      const safeTop = isMobile ? 82 : 66;
      const safeRight = !isMobile && drawer === 'summary' ? 406 : 12;
      const safeBottom = isMobile
        ? drawer !== 'none'
          ? Math.round(viewH * 0.56)
          : 58
        : drawer !== 'none' && drawer !== 'summary'
        ? 272
        : 58;

      const freeW = Math.max(240, viewW - safeLeft - safeRight);
      const freeH = Math.max(180, viewH - safeTop - safeBottom);
      const freeCenterX = safeLeft + freeW / 2;
      const freeCenterY = safeTop + freeH / 2;

      const worldBox =
        sel === 'all'
          ? { x: 18, y: 18, w: WORLD_W - 36, h: WORLD_H - 28 }
          : {
              x: ROOM_CONFIGS[sel].bounds.x - 14,
              y: ROOM_CONFIGS[sel].bounds.y - 14,
              w: ROOM_CONFIGS[sel].bounds.w + 28,
              h: ROOM_CONFIGS[sel].bounds.h + 28,
            };

      const zoom = Math.min(
        freeW / worldBox.w,
        freeH / worldBox.h,
        sel === 'all' ? (isMobile ? 0.88 : 1.35) : isMobile ? 1.35 : 2.15
      );
      const worldCenterX = worldBox.x + worldBox.w / 2;
      const worldCenterY = worldBox.y + worldBox.h / 2;

      return {
        x: worldCenterX - (freeCenterX - viewW / 2) / zoom,
        y: worldCenterY - (freeCenterY - viewH / 2) / zoom,
        zoom,
      };
    };

    const claimFreeBridgeSlot = (agents: SimAgent[], preferredIdx: number): number | null => {
      const used = new Set(
        agents
          .map((a) => a.bridgeSlotIdx)
          .filter((idx): idx is number => idx !== null)
      );
      for (let offset = 0; offset < BRIDGE_EXCLUSIVE_SLOTS.length; offset++) {
        const cand = (preferredIdx + offset) % BRIDGE_EXCLUSIVE_SLOTS.length;
        if (!used.has(cand)) return cand;
      }
      return null;
    };

    const stepSimulation = (now: number, dt: number) => {
      const sim = simRef.current;
      const speedPx = 132;

      if (now >= sim.nextMeetingAt && sim.agents.length >= 2) {
        const idlePool = sim.agents.filter(
          (a) => a.visualState === 'IDLE' && a.phase === 'AT_DESK'
        );
        if (idlePool.length >= 2) {
          const picked = idlePool.slice(0, 2);
          picked.forEach((ag, i) => {
            const slotIdx = claimFreeBridgeSlot(sim.agents, i + 2);
            if (slotIdx === null) return;
            const slot = BRIDGE_EXCLUSIVE_SLOTS[slotIdx];
            ag.phase = 'WALK_TO_MEETING';
            ag.bridgeSlotIdx = slotIdx;
            ag.waypoints = buildOfficeWaypoints(
              ag.x,
              ag.y,
              slot.x,
              slot.y,
              ag.botId,
              true
            );
            ag.phaseUntil = now + 9000;
          });
        }
        sim.nextMeetingAt = now + 18000;
      }

      for (const ag of sim.agents) {
        if (ag.visualState === 'OFFLINE') {
          if (ag.phase === 'AT_DESK') {
            ag.x = ag.deskX;
            ag.y = ag.deskY;
            ag.spriteState = 'paused';
            continue;
          }
          if (ag.phase !== 'WALK_TO_DESK') {
            ag.phase = 'WALK_TO_DESK';
            ag.bridgeSlotIdx = null;
            ag.waypoints = buildOfficeWaypoints(
              ag.x,
              ag.y,
              ag.deskX,
              ag.deskY,
              ag.botId,
              false
            );
          }
        }

        if (
          ag.visualState === 'EXECUTING' &&
          ag.phase === 'AT_DESK' &&
          now >= ag.nextDispatchAt
        ) {
          const slotIdx = claimFreeBridgeSlot(sim.agents, ag.index);
          if (slotIdx !== null) {
            const slot = BRIDGE_EXCLUSIVE_SLOTS[slotIdx];
            ag.phase = 'WALK_TO_DISPATCH';
            ag.bridgeSlotIdx = slotIdx;
            ag.waypoints = buildOfficeWaypoints(
              ag.x,
              ag.y,
              slot.x,
              slot.y,
              ag.botId,
              true
            );
          }
        }

        if (
          ag.phase === 'WALK_TO_DISPATCH' ||
          ag.phase === 'WALK_TO_MEETING' ||
          ag.phase === 'WALK_TO_DESK'
        ) {
          const wp = ag.waypoints[0];
          if (!wp) {
            ag.phase = 'AT_DESK';
            ag.bridgeSlotIdx = null;
            continue;
          }
          const dx = wp.x - ag.x;
          const dy = wp.y - ag.y;
          const dist = Math.hypot(dx, dy);

          if (dist <= 4) {
            ag.x = wp.x;
            ag.y = wp.y;
            ag.waypoints.shift();
            if (ag.waypoints.length === 0) {
              if (ag.phase === 'WALK_TO_DISPATCH') {
                ag.phase = 'DISPATCH_AT_SCREEN';
                ag.phaseUntil = now + 3800;
                const slot =
                  BRIDGE_EXCLUSIVE_SLOTS[ag.bridgeSlotIdx ?? 0] ??
                  BRIDGE_EXCLUSIVE_SLOTS[0];
                ag.facing = slot.facing;
                ag.spriteState = 'pointing';
                sim.pulses.push({
                  x: ag.x,
                  y: ag.y - 36,
                  targetX: BRIDGE_HDMI_SCREEN.x + BRIDGE_HDMI_SCREEN.w / 2,
                  targetY: BRIDGE_HDMI_SCREEN.y + BRIDGE_HDMI_SCREEN.h - 10,
                  progress: 0,
                  color: ROOM_CONFIGS[ag.botId].accent,
                });
                ag.lastPulseAt = now;
              } else if (ag.phase === 'WALK_TO_MEETING') {
                ag.phase = 'MEETING_TALK';
                ag.phaseUntil = now + 6200;
                const slot =
                  BRIDGE_EXCLUSIVE_SLOTS[ag.bridgeSlotIdx ?? 2] ??
                  BRIDGE_EXCLUSIVE_SLOTS[2];
                ag.facing = slot.facing;
                ag.spriteState = 'pointing';
              } else {
                ag.phase = 'AT_DESK';
                ag.bridgeSlotIdx = null;
                ag.facing = ag.deskX < WORLD_W / 2 ? 'right' : 'left';
                ag.spriteState =
                  ag.visualState === 'OFFLINE' ? 'paused' : 'typing';
                ag.nextDispatchAt = now + 7500 + ag.index * 1800;
              }
            }
          } else {
            const step = Math.min(dist, speedPx * dt);
            ag.x += (dx / dist) * step;
            ag.y += (dy / dist) * step;
            if (Math.abs(dx) > 1.5) {
              ag.facing = dx >= 0 ? 'right' : 'left';
            }
            ag.spriteState = 'walking';
          }
        } else if (ag.phase === 'DISPATCH_AT_SCREEN') {
          ag.spriteState = 'pointing';
          if (now - ag.lastPulseAt > 1200) {
            sim.pulses.push({
              x: ag.x,
              y: ag.y - 36,
              targetX: BRIDGE_HDMI_SCREEN.x + BRIDGE_HDMI_SCREEN.w / 2,
              targetY: BRIDGE_HDMI_SCREEN.y + BRIDGE_HDMI_SCREEN.h - 10,
              progress: 0,
              color: ROOM_CONFIGS[ag.botId].accent,
            });
            ag.lastPulseAt = now;
          }
          if (now >= ag.phaseUntil) {
            ag.phase = 'WALK_TO_DESK';
            ag.waypoints = buildOfficeWaypoints(
              ag.x,
              ag.y,
              ag.deskX,
              ag.deskY,
              ag.botId,
              false
            );
          }
        } else if (ag.phase === 'MEETING_TALK') {
          ag.spriteState = ag.index % 2 === 0 ? 'pointing' : 'typing';
          if (now >= ag.phaseUntil || ag.visualState === 'EXECUTING') {
            ag.phase = 'WALK_TO_DESK';
            ag.waypoints = buildOfficeWaypoints(
              ag.x,
              ag.y,
              ag.deskX,
              ag.deskY,
              ag.botId,
              false
            );
          }
        } else {
          ag.x = ag.deskX;
          ag.y = ag.deskY;
          ag.facing = ag.deskX < WORLD_W / 2 ? 'right' : 'left';
          ag.spriteState = ag.visualState === 'OFFLINE' ? 'paused' : 'typing';
        }
      }

      sim.pulses = sim.pulses
        .map((p) => ({ ...p, progress: p.progress + dt * 1.45 }))
        .filter((p) => p.progress < 1);
    };

    const render = (now: number) => {
      const canvas = canvasRef.current;
      if (!canvas) {
        rafId = requestAnimationFrame(render);
        return;
      }
      const ctx = canvas.getContext('2d');
      if (!ctx) {
        rafId = requestAnimationFrame(render);
        return;
      }

      const sim = simRef.current;
      const dt = Math.min(0.05, Math.max(0.001, (now - sim.lastFrameMs) / 1000));
      sim.lastFrameMs = now;
      sim.tick += 1;

      stepSimulation(now, dt);

      if (!sim.userOverrideCam) {
        const camTarget = fitToViewport(
          selectedBotRef.current,
          sim.viewW,
          sim.viewH,
          activeDrawerRef.current
        );
        const lerpAlpha = 1 - Math.exp(-6.5 * dt);
        sim.camX += (camTarget.x - sim.camX) * lerpAlpha;
        sim.camY += (camTarget.y - sim.camY) * lerpAlpha;
        sim.camZoom += (camTarget.zoom - sim.camZoom) * lerpAlpha;
      }

      const dpr = canvas.width / Math.max(1, sim.viewW);
      const snap = snapshotRef.current;

      const toScreen = (wx: number, wy: number) => ({
        sx: (wx - sim.camX) * sim.camZoom + sim.viewW / 2,
        sy: (wy - sim.camY) * sim.camZoom + sim.viewH / 2,
      });

      // Clear 100% of physical canvas every frame before camera transforms (prevents ghosting/trails)
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.fillStyle = '#0b0e14';
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.restore();

      ctx.save();
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Apply world camera transform for Layers 1, 2, 3
      ctx.translate(sim.viewW / 2, sim.viewH / 2);
      ctx.scale(sim.camZoom, sim.camZoom);
      ctx.translate(-sim.camX, -sim.camY);

      // --- LAYER 1: Floors, Grid, Corridors & Walls ---
      drawFloorAndWallsLayer(
        ctx,
        snap,
        selectedBotRef.current === 'all' ? 'bridge' : selectedBotRef.current,
        sim.hoveredRoom,
        sim.tick
      );

      // --- LAYER 2: Wall Screens (HDMI1, Macro, Orderbook, Spikes) & Furniture ---
      drawFurnitureAndScreensLayer(
        ctx,
        snap,
        sim.hoveredObject,
        sim.tick,
        sim.pulses.length > 0
      );

      // Draw all workstation desks strictly in Layer 2 before characters
      (['oro', 'btc', 'deriv'] as BotId[]).forEach((botId) => {
        const room = ROOM_CONFIGS[botId];
        const b = snap?.bots?.[botId];
        const isOff = Boolean(
          b &&
            (b.node_state === 'down' ||
              b.status.active_state !== 'active' ||
              b.status.killswitch_active)
        );
        const chartType =
          botId === 'oro' ? 'gold' : botId === 'btc' ? 'btc' : 'deriv';
        room.desks.forEach((desk, idx) => {
          drawWorkstationDesk(
            ctx,
            desk.x,
            desk.y,
            room.accent,
            isOff,
            sim.tick,
            idx + 1,
            chartType
          );
        });
      });

      // --- LAYER 3: Characters sorted strictly by Y coordinate + Outbound Pulses ---
      const intSpriteScale = Math.max(1, Math.round(sim.camZoom));
      const worldDrawW = (SPRITE_W * intSpriteScale) / sim.camZoom;
      const drawW = Math.min(40, Math.max(28, worldDrawW));
      const drawH = drawW * 1.5;
      const animFrame = Math.floor(sim.tick / 10) % 4;

      const sortedAgents = [...sim.agents].sort((a, b) => a.y - b.y);
      for (const ag of sortedAgents) {
        const room = ROOM_CONFIGS[ag.botId];
        const { canvas: spr } = getAgentSprite(
          ag.data.agent_id || ag.key,
          ag.index,
          ag.spriteState,
          animFrame,
          ag.facing,
          room.accent
        );
        const drawX = Math.round(ag.x - drawW / 2);
        const drawY = Math.round(ag.y - drawH);
        const isSel =
          selectedBotRef.current === ag.botId &&
          selectedAgentIdRef.current === ag.data.agent_id;
        const isHov = sim.hoveredAgentKey === ag.key;

        if (isSel || isHov) {
          ctx.beginPath();
          ctx.ellipse(ag.x, ag.y - 1, 16, 6, 0, 0, Math.PI * 2);
          ctx.fillStyle = isSel
            ? 'rgba(59, 130, 246, 0.38)'
            : 'rgba(255, 255, 255, 0.2)';
          ctx.fill();
        }

        ctx.save();
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(spr, 0, 0, 32, 48, drawX, drawY, drawW, drawH);
        ctx.restore();
      }

      drawSignalPulses(ctx, sim.pulses);
      ctx.restore();

      // Switch to crisp Screen-Space Coordinates for Layers 4 & 5
      ctx.save();
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // --- LAYER 4: Compact Single-Line Nameplates under feet ---
      for (const ag of sortedAgents) {
        const pt = toScreen(ag.x, ag.y);
        const isSel =
          selectedBotRef.current === ag.botId &&
          selectedAgentIdRef.current === ag.data.agent_id;
        const dotColor =
          ag.visualState === 'OFFLINE'
            ? PALETTE.accentRed
            : ag.visualState === 'EXECUTING'
            ? PALETTE.accentGreen
            : PALETTE.accentAmber;

        if (ag.spriteState === 'paused') {
          const headPt = toScreen(ag.x + 12, ag.y - 44);
          const floatZ = (Math.floor(sim.tick / 16) % 4) * 3;
          ctx.textAlign = 'left';
          ctx.font = 'bold 11px "JetBrains Mono", monospace';
          ctx.fillStyle = '#93c5fd';
          ctx.fillText('Zzz', headPt.sx, headPt.sy - floatZ);
        }

        drawScreenNameplate(
          ctx,
          pt.sx,
          pt.sy,
          ag.data.display_name,
          dotColor,
          isSel
        );
      }

      // --- LAYER 5: Speech Bubbles in final top pass with AABB Collision Avoidance ---
      const curSelected = selectedBotRef.current;
      const isGlobal = curSelected === 'all';

      // Score and filter candidates
      const prioritized = sortedAgents
        .map((ag) => {
          const isHov = sim.hoveredAgentKey === ag.key;
          const isSel =
            curSelected === ag.botId &&
            selectedAgentIdRef.current === ag.data.agent_id;
          const isDispatching =
            ag.phase === 'DISPATCH_AT_SCREEN' || ag.phase === 'MEETING_TALK';
          const isExecInRoom = !isGlobal && ag.botId === curSelected && ag.visualState === 'EXECUTING';
          const isExecGlobal = isGlobal && ag.visualState === 'EXECUTING';

          let priority = 0;
          if (isSel || isHov) priority = 100;
          else if (isDispatching) priority = 80;
          else if (isExecInRoom) priority = 60;
          else if (isExecGlobal) priority = 40;
          else if (!isGlobal && ag.botId === curSelected && ag.visualState !== 'OFFLINE') priority = 20;

          return { ag, isHov, isSel, priority };
        })
        .filter((c) => c.priority > 0)
        .sort(
          (a, b) =>
            b.priority - a.priority ||
            b.ag.lastSignalChangeAt - a.ag.lastSignalChangeAt
        );

      // In GLOBAL view: strict max 2 bubbles simultaneously; inside an office or on click/hover: show full dialogue
      const chosenCandidates = isGlobal ? prioritized.slice(0, 2) : prioritized.slice(0, 4);

      const bubbles: ScreenSpeechBubble[] = chosenCandidates.map(({ ag, isHov, isSel }) => {
        const headScreen = toScreen(ag.x, ag.y - 48);
        const footScreen = toScreen(ag.x, ag.y);
        const showFull = isHov || isSel || !isGlobal;
        const lines = showFull
          ? wrapTextLines(ag.data.dialogue || ag.data.metric, 42)
          : [truncateText(ag.data.dialogue || ag.data.metric, 42)];

        ctx.font = '500 10.5px "JetBrains Mono", monospace';
        const maxLineW = Math.max(...lines.map((ln) => ctx.measureText(ln).width));
        ctx.font = 'bold 10px "JetBrains Mono", monospace';
        const speakerW = ctx.measureText(ag.data.display_name).width;

        const bw = Math.max(145, Math.min(315, Math.ceil(Math.max(maxLineW, speakerW) + 20)));
        const bh = 22 + lines.length * 14;

        return {
          anchorX: headScreen.sx,
          headY: headScreen.sy,
          footY: footScreen.sy,
          w: bw,
          h: bh,
          x: 0,
          y: 0,
          tailX: headScreen.sx,
          tailDir: 'down',
          speaker: ag.data.display_name,
          lines,
          accent: ROOM_CONFIGS[ag.botId].accent,
        };
      });

      const hdmiTopLeft = toScreen(BRIDGE_HDMI_SCREEN.x, BRIDGE_HDMI_SCREEN.y);
      const hdmiBotRight = toScreen(
        BRIDGE_HDMI_SCREEN.x + BRIDGE_HDMI_SCREEN.w,
        BRIDGE_HDMI_SCREEN.y + BRIDGE_HDMI_SCREEN.h
      );
      const hdmiScreenRect: Rect = {
        x: hdmiTopLeft.sx,
        y: hdmiTopLeft.sy,
        w: hdmiBotRight.sx - hdmiTopLeft.sx,
        h: hdmiBotRight.sy - hdmiTopLeft.sy,
      };

      resolveScreenBubbleCollisions(bubbles, hdmiScreenRect, sim.viewW, sim.viewH);
      for (const b of bubbles) {
        drawScreenSpeechBubble(ctx, b);
      }

      ctx.restore();
      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);
    return () => cancelAnimationFrame(rafId);
  }, []);

  const screenToWorld = (clientX: number, clientY: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const sim = simRef.current;
    const sx = clientX - rect.left;
    const sy = clientY - rect.top;
    return {
      sx,
      sy,
      wx: (sx - sim.viewW / 2) / sim.camZoom + sim.camX,
      wy: (sy - sim.viewH / 2) / sim.camZoom + sim.camY,
    };
  };

  const hitTestAgent = (wx: number, wy: number, hitPadding = 0): SimAgent | null => {
    const sorted = [...simRef.current.agents].sort((a, b) => b.y - a.y);
    for (const ag of sorted) {
      if (
        wx >= ag.x - SPRITE_W / 2 - 6 - hitPadding &&
        wx <= ag.x + SPRITE_W / 2 + 6 + hitPadding &&
        wy >= ag.y - SPRITE_H - 6 - hitPadding &&
        wy <= ag.y + 18 + hitPadding
      ) {
        return ag;
      }
    }
    return null;
  };

  const hitTestRoom = (wx: number, wy: number): RoomId | null => {
    for (const id of ['oro', 'btc', 'deriv', 'bridge'] as RoomId[]) {
      const b = ROOM_CONFIGS[id].bounds;
      if (wx >= b.x && wx <= b.x + b.w && wy >= b.y && wy <= b.y + b.h) {
        return id;
      }
    }
    return null;
  };

  const handleTapOrClick = (clientX: number, clientY: number, isTouch: boolean) => {
    const pt = screenToWorld(clientX, clientY);
    if (!pt) return;
    const hitPad = isTouch ? 16 : 4;

    const ag = hitTestAgent(pt.wx, pt.wy, hitPad);
    if (ag) {
      setPinnedCard(null);
      onSelectAgentRef.current(ag.botId, ag.data.agent_id);
      return;
    }

    const obj = findHoveredObject(pt.wx, pt.wy, hitPad);
    if (obj) {
      if (obj.kind === 'rack' && obj.botId !== 'bridge') {
        setPinnedCard(null);
        onOpenLogsRef.current(obj.botId);
        return;
      }
      if (obj.kind === 'hdmi1') {
        setPinnedCard(null);
        onOpenOrchestratorRef.current();
        return;
      }
      if (obj.kind === 'conference') {
        setPinnedCard(null);
        onOpenMt5Ref.current();
        return;
      }
      if (obj.kind === 'screen' && obj.botId !== 'bridge') {
        setPinnedCard(null);
        onSelectAgentRef.current(obj.botId, null);
        return;
      }
      if (obj.kind === 'lounge' || obj.kind === 'board' || obj.kind === 'vault') {
        setPinnedCard(getObjectTooltipLines(obj, snapshotRef.current));
        return;
      }
    }

    setPinnedCard(null);
    const room = hitTestRoom(pt.wx, pt.wy);
    if (room === 'oro' || room === 'btc' || room === 'deriv') {
      onSelectAgentRef.current(room, null);
    } else if (room === 'bridge') {
      onOpenMt5Ref.current();
    } else {
      onSelectBotRef.current('all');
    }
  };

  return (
    <div ref={containerRef} className="relative w-full h-full bg-[#0b0e14] overflow-hidden">
      <canvas
        ref={canvasRef}
        style={{ touchAction: 'none' }}
        className={`w-full h-full block ${
          pointersRef.current.size > 0 && dragMovedRef.current
            ? 'cursor-grabbing'
            : cursorPointer
            ? 'cursor-pointer'
            : 'cursor-grab'
        }`}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
          pointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
          if (pointersRef.current.size === 1) {
            dragMovedRef.current = false;
            pinchStartDistRef.current = null;
          } else if (pointersRef.current.size === 2) {
            const pts = Array.from(pointersRef.current.values());
            pinchStartDistRef.current = Math.hypot(
              pts[1].x - pts[0].x,
              pts[1].y - pts[0].y
            );
            pinchStartZoomRef.current = simRef.current.camZoom;
            dragMovedRef.current = true;
          }
        }}
        onPointerMove={(e) => {
          const pointers = pointersRef.current;
          const sim = simRef.current;

          if (pointers.has(e.pointerId)) {
            const prev = pointers.get(e.pointerId)!;
            pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });

            if (pointers.size === 2 && pinchStartDistRef.current) {
              const pts = Array.from(pointers.values());
              const curDist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
              if (pinchStartDistRef.current > 10) {
                const midX = (pts[0].x + pts[1].x) / 2;
                const midY = (pts[0].y + pts[1].y) / 2;
                const canvasRect = canvasRef.current?.getBoundingClientRect();
                const sx = midX - (canvasRect?.left ?? 0);
                const sy = midY - (canvasRect?.top ?? 0);
                const wxBefore = (sx - sim.viewW / 2) / sim.camZoom + sim.camX;
                const wyBefore = (sy - sim.viewH / 2) / sim.camZoom + sim.camY;

                const nextZoom = Math.max(
                  0.42,
                  Math.min(3.0, pinchStartZoomRef.current * (curDist / pinchStartDistRef.current))
                );
                sim.userOverrideCam = true;
                setManualCam(true);
                sim.camX = wxBefore - (sx - sim.viewW / 2) / nextZoom;
                sim.camY = wyBefore - (sy - sim.viewH / 2) / nextZoom;
                sim.camZoom = nextZoom;
              }
              return;
            }

            if (pointers.size === 1) {
              const dx = e.clientX - prev.x;
              const dy = e.clientY - prev.y;
              if (Math.hypot(dx, dy) > 4 || dragMovedRef.current) {
                dragMovedRef.current = true;
                sim.userOverrideCam = true;
                setManualCam(true);
                sim.camX -= dx / sim.camZoom;
                sim.camY -= dy / sim.camZoom;
              }
              return;
            }
          }

          if (e.pointerType !== 'touch') {
            const pt = screenToWorld(e.clientX, e.clientY);
            if (!pt) return;
            const ag = hitTestAgent(pt.wx, pt.wy, 4);
            const obj = ag ? null : findHoveredObject(pt.wx, pt.wy, 2);
            const room = hitTestRoom(pt.wx, pt.wy);

            sim.hoveredAgentKey = ag ? ag.key : null;
            sim.hoveredObject = obj;
            sim.hoveredRoom = room;
            setCursorPointer(Boolean(ag || obj || room));

            if (ag) {
              setTooltip({
                x: pt.sx,
                y: pt.sy,
                title: ag.data.display_name,
                subtitle: `${ag.botId.toUpperCase()} · ${ag.visualState}${ag.data.metric ? ` · ${ag.data.metric}` : ''}`,
                detail: ag.data.dialogue,
              });
            } else if (obj) {
              const info = getObjectTooltipLines(obj, snapshotRef.current);
              setTooltip({
                x: pt.sx,
                y: pt.sy,
                ...info,
              });
            } else {
              setTooltip(null);
            }
          }
        }}
        onPointerUp={(e) => {
          const wasMultiOrDrag = dragMovedRef.current || pointersRef.current.size > 1;
          pointersRef.current.delete(e.pointerId);
          if (pointersRef.current.size < 2) {
            pinchStartDistRef.current = null;
          }
          if (!wasMultiOrDrag && pointersRef.current.size === 0) {
            handleTapOrClick(e.clientX, e.clientY, e.pointerType === 'touch');
          }
          if (pointersRef.current.size === 0) {
            dragMovedRef.current = false;
          }
        }}
        onPointerCancel={(e) => {
          pointersRef.current.delete(e.pointerId);
          pinchStartDistRef.current = null;
          dragMovedRef.current = false;
        }}
        onPointerLeave={() => {
          const sim = simRef.current;
          sim.hoveredAgentKey = null;
          sim.hoveredObject = null;
          sim.hoveredRoom = null;
          setTooltip(null);
          setCursorPointer(false);
        }}
        onWheel={(e) => {
          const sim = simRef.current;
          const pt = screenToWorld(e.clientX, e.clientY);
          if (!pt) return;
          const factor = e.deltaY < 0 ? 1.12 : 0.89;
          const nextZoom = Math.max(0.42, Math.min(3.0, sim.camZoom * factor));
          sim.userOverrideCam = true;
          setManualCam(true);
          sim.camX = pt.wx - (pt.sx - sim.viewW / 2) / nextZoom;
          sim.camY = pt.wy - (pt.sy - sim.viewH / 2) / nextZoom;
          sim.camZoom = nextZoom;
        }}
      />

      {/* Desktop Hover Tooltip */}
      {tooltip && (
        <div
          className="pointer-events-none absolute z-30 max-w-[270px] rounded-md border border-slate-700 bg-[#14171d]/95 px-2.5 py-2 shadow-xl backdrop-blur-md font-mono"
          style={{
            left: Math.min(tooltip.x + 14, Math.max(12, simRef.current.viewW - 290)),
            top: Math.max(70, tooltip.y - 12),
          }}
        >
          <div className="text-[11px] font-bold text-white leading-tight">{tooltip.title}</div>
          {tooltip.subtitle && (
            <div className="text-[10px] text-sky-300 mt-0.5 leading-tight">{tooltip.subtitle}</div>
          )}
          {tooltip.detail && (
            <div className="text-[10px] text-slate-300 mt-1 leading-snug break-words">
              {tooltip.detail}
            </div>
          )}
        </div>
      )}

      {/* Tapped Lounge / Coffee / Board / Vault Quick Info Card */}
      {pinnedCard && (
        <div className="pointer-events-auto absolute top-20 left-1/2 -translate-x-1/2 z-30 w-[90vw] max-w-xs rounded-lg border border-slate-700 bg-[#14171d]/95 px-3 py-2.5 shadow-2xl backdrop-blur-md font-mono">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="text-xs font-bold text-white">{pinnedCard.title}</div>
              {pinnedCard.subtitle && (
                <div className="text-[10px] text-emerald-300 mt-0.5">{pinnedCard.subtitle}</div>
              )}
              {pinnedCard.detail && (
                <div className="text-[10px] text-slate-300 mt-1">{pinnedCard.detail}</div>
              )}
            </div>
            <button
              type="button"
              onClick={() => setPinnedCard(null)}
              className="p-0.5 rounded text-slate-400 hover:text-white hover:bg-slate-800"
              aria-label="Cerrar tarjeta"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      {/* Floating Corner Zoom Controls (+, -, Centrar) */}
      <div className="pointer-events-auto fixed bottom-16 right-3 z-20 flex flex-col gap-1.5">
        <button
          type="button"
          onClick={() => handleStepZoom(1.22)}
          className="w-9 h-9 rounded-lg bg-[#14171d]/90 hover:bg-[#1e222b] border border-slate-700/80 text-slate-200 flex items-center justify-center shadow-lg backdrop-blur-md transition"
          title="Acercar"
          aria-label="Acercar"
        >
          <Plus className="w-4 h-4" />
        </button>
        <button
          type="button"
          onClick={() => handleStepZoom(0.82)}
          className="w-9 h-9 rounded-lg bg-[#14171d]/90 hover:bg-[#1e222b] border border-slate-700/80 text-slate-200 flex items-center justify-center shadow-lg backdrop-blur-md transition"
          title="Alejar"
          aria-label="Alejar"
        >
          <Minus className="w-4 h-4" />
        </button>
        <button
          type="button"
          onClick={handleCenterView}
          className={`w-9 h-9 rounded-lg border flex items-center justify-center shadow-lg backdrop-blur-md transition ${
            manualCam
              ? 'bg-blue-600/30 border-blue-400 text-blue-200'
              : 'bg-[#14171d]/90 hover:bg-[#1e222b] border-slate-700/80 text-slate-300 hover:text-white'
          }`}
          title="Centrar vista"
          aria-label="Centrar vista"
        >
          <Crosshair className="w-4 h-4" />
        </button>
      </div>
    </div>
  );
}
