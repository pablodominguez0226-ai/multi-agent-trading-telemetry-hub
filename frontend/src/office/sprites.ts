export type SpriteState =
  | 'typing'
  | 'walking'
  | 'pointing'
  | 'celebrating'
  | 'paused';

export type FacingDir = 'left' | 'right';

export interface AgentAppearance {
  accentMain: string;
  accentShade: string;
  accentHighlight: string;
  skin: string;
  skinShade: string;
  hair: string;
  hairHighlight: string;
  hairStyle: 'parted' | 'spiky' | 'slick' | 'bob';
  glasses: boolean;
  outfit: 'suit' | 'hoodie';
  garmentBase: string;
  garmentHighlight: string;
  garmentShadow: string;
  shirt: string;
}

const SKIN_TONES = [
  { skin: '#f1c29b', skinShade: '#d19a72' },
  { skin: '#e5b088', skinShade: '#c48a62' },
  { skin: '#c98b5f', skinShade: '#a26a44' },
  { skin: '#f6cfb0', skinShade: '#d9a986' },
];

const HAIR_TONES = [
  { hair: '#1e1b24', hairHighlight: '#3b3546' },
  { hair: '#422818', hairHighlight: '#6b442b' },
  { hair: '#141821', hairHighlight: '#334155' },
  { hair: '#6b4c2f', hairHighlight: '#9a7149' },
  { hair: '#0f172a', hairHighlight: '#475569' },
];

const HAIR_STYLES: AgentAppearance['hairStyle'][] = [
  'parted',
  'spiky',
  'slick',
  'bob',
];

const ACCENTS = [
  { main: '#f59e0b', shade: '#b45309', highlight: '#fde68a' },
  { main: '#3b82f6', shade: '#1d4ed8', highlight: '#93c5fd' },
  { main: '#10b981', shade: '#047857', highlight: '#6ee7b7' },
  { main: '#8b5cf6', shade: '#6d28d9', highlight: '#c4b5fd' },
  { main: '#f97316', shade: '#c2410c', highlight: '#fdba74' },
];

const GARMENTS = [
  { base: '#1e2430', highlight: '#2e374a', shadow: '#12161f' },
  { base: '#252b38', highlight: '#374151', shadow: '#161a22' },
  { base: '#1f2937', highlight: '#334155', shadow: '#111827' },
  { base: '#27272a', highlight: '#3f3f46', shadow: '#18181b' },
];

const spriteCache = new Map<string, HTMLCanvasElement>();

function hashString(str: string): number {
  let h = 0;
  for (let i = 0; i < str.length; i++) {
    h = (h * 31 + str.charCodeAt(i)) | 0;
  }
  return Math.abs(h);
}

export function resolveAgentAppearance(
  agentId: string,
  index: number,
  officeAccent?: string
): AgentAppearance {
  const h = hashString(`${agentId}-${index}`);
  const skin = SKIN_TONES[(h + index) % SKIN_TONES.length];
  const hair = HAIR_TONES[(h >> 1) % HAIR_TONES.length];
  const hairStyle = HAIR_STYLES[(h + index) % HAIR_STYLES.length];
  const garment = GARMENTS[(h >> 2) % GARMENTS.length];
  const defaultAccent = ACCENTS[(index + h) % ACCENTS.length];
  const lower = agentId.toLowerCase();
  const glasses =
    lower.includes('risk') ||
    lower.includes('macro') ||
    lower.includes('manager') ||
    h % 3 === 0;
  const outfit: 'suit' | 'hoodie' =
    lower.includes('sniper') ||
    lower.includes('smc') ||
    lower.includes('liq') ||
    lower.includes('quant') ||
    index % 2 === 1
      ? 'hoodie'
      : 'suit';

  return {
    accentMain: officeAccent || defaultAccent.main,
    accentShade: defaultAccent.shade,
    accentHighlight: defaultAccent.highlight,
    skin: skin.skin,
    skinShade: skin.skinShade,
    hair: hair.hair,
    hairHighlight: hair.hairHighlight,
    hairStyle,
    glasses,
    outfit,
    garmentBase: garment.base,
    garmentHighlight: garment.highlight,
    garmentShadow: garment.shadow,
    shirt: '#f8fafc',
  };
}

function px(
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

// High-detail 32x48 offscreen ZEP-style pixel-art character with dark #090b0e outline
function drawHead(
  ctx: CanvasRenderingContext2D,
  app: AgentAppearance,
  oy: number,
  facing: FacingDir,
  sleeping: boolean
) {
  const dir = facing === 'right' ? 1 : -1;

  // Crisp #090b0e outer head silhouette
  px(ctx, 10, 3 + oy, 12, 13, '#090b0e');
  px(ctx, 9, 5 + oy, 14, 10, '#090b0e');

  // Face & jaw shading
  px(ctx, 11, 6 + oy, 10, 9, app.skin);
  px(ctx, 11, 14 + oy, 10, 1, app.skinShade);
  px(ctx, dir > 0 ? 10 : 21, 10 + oy, 1, 3, app.skinShade);

  // Detailed shaded hair
  if (app.hairStyle === 'parted') {
    px(ctx, 10, 3 + oy, 12, 4, app.hair);
    px(ctx, 12, 3 + oy, 6, 1, app.hairHighlight);
    px(ctx, dir > 0 ? 10 : 19, 6 + oy, 3, 4, app.hair);
    px(ctx, 11, 6 + oy, 10, 1, app.hair);
  } else if (app.hairStyle === 'spiky') {
    px(ctx, 10, 4 + oy, 12, 3, app.hair);
    px(ctx, 11, 2 + oy, 2, 2, app.hair);
    px(ctx, 15, 1 + oy, 3, 3, app.hairHighlight);
    px(ctx, 19, 2 + oy, 2, 2, app.hair);
    px(ctx, dir > 0 ? 10 : 20, 6 + oy, 2, 3, app.hair);
  } else if (app.hairStyle === 'slick') {
    px(ctx, 10, 3 + oy, 12, 3, app.hair);
    px(ctx, 11, 2 + oy, 10, 2, app.hair);
    px(ctx, 13, 3 + oy, 6, 1, app.hairHighlight);
    px(ctx, dir > 0 ? 10 : 20, 6 + oy, 2, 4, app.hair);
  } else {
    px(ctx, 10, 3 + oy, 12, 4, app.hair);
    px(ctx, 9, 6 + oy, 2, 8, app.hair);
    px(ctx, 21, 6 + oy, 2, 8, app.hair);
    px(ctx, 12, 4 + oy, 7, 1, app.hairHighlight);
  }

  // Eyes with specular glint
  const shift = dir > 0 ? 1 : -1;
  const ex1 = 13 + shift;
  const ex2 = 17 + shift;
  if (sleeping) {
    px(ctx, ex1, 10 + oy, 2, 1, '#334155');
    px(ctx, ex2, 10 + oy, 2, 1, '#334155');
  } else {
    px(ctx, ex1, 9 + oy, 2, 2, '#0f172a');
    px(ctx, ex2, 9 + oy, 2, 2, '#0f172a');
    px(ctx, ex1, 9 + oy, 1, 1, '#f8fafc');
    px(ctx, ex2, 9 + oy, 1, 1, '#f8fafc');
  }

  // Optional analyst glasses
  if (app.glasses && !sleeping) {
    px(ctx, ex1 - 1, 8 + oy, 4, 1, '#94a3b8');
    px(ctx, ex2 - 1, 8 + oy, 4, 1, '#94a3b8');
    px(ctx, ex1 + 3, 9 + oy, 1, 1, '#cbd5e1');
    px(ctx, ex1 - 1, 11 + oy, 4, 1, '#64748b');
    px(ctx, ex2 - 1, 11 + oy, 4, 1, '#64748b');
  }

  // Mouth expression
  px(ctx, 15 + shift, 13 + oy, 2, 1, sleeping ? '#b47b56' : '#9a5f42');
}

function drawTorso(
  ctx: CanvasRenderingContext2D,
  app: AgentAppearance,
  oy: number
) {
  // Neck
  px(ctx, 14, 15 + oy, 4, 2, app.skinShade);

  // Outer torso outline
  px(ctx, 8, 17 + oy, 16, 15, '#090b0e');

  if (app.outfit === 'hoodie') {
    px(ctx, 9, 18 + oy, 14, 13, app.garmentBase);
    px(ctx, 9, 18 + oy, 14, 2, app.garmentHighlight);
    px(ctx, 11, 16 + oy, 10, 3, app.garmentHighlight);
    px(ctx, 13, 17 + oy, 6, 2, app.garmentShadow);
    px(ctx, 14, 19 + oy, 1, 5, '#e2e8f0');
    px(ctx, 17, 19 + oy, 1, 5, '#e2e8f0');
    px(ctx, 11, 25 + oy, 10, 4, app.garmentShadow);
    px(ctx, 11, 24 + oy, 10, 1, app.accentMain);
    px(ctx, 10, 30 + oy, 12, 1, app.garmentShadow);
  } else {
    px(ctx, 9, 18 + oy, 14, 13, app.garmentBase);
    px(ctx, 9, 18 + oy, 14, 2, app.garmentHighlight);
    px(ctx, 12, 18 + oy, 2, 6, app.garmentShadow);
    px(ctx, 18, 18 + oy, 2, 6, app.garmentShadow);
    px(ctx, 13, 17 + oy, 6, 2, app.shirt);
    px(ctx, 14, 19 + oy, 4, 6, '#e2e8f0');
    px(ctx, 15, 18 + oy, 2, 2, app.accentShade);
    px(ctx, 15, 20 + oy, 2, 8, app.accentMain);
    px(ctx, 15, 21 + oy, 1, 5, app.accentHighlight);
    px(ctx, 15, 29 + oy, 2, 1, '#64748b');
    px(ctx, 10, 30 + oy, 12, 1, app.garmentShadow);
  }
}

function renderSpriteFrame(
  app: AgentAppearance,
  state: SpriteState,
  frame: number,
  facing: FacingDir
): HTMLCanvasElement {
  const canvas = document.createElement('canvas');
  canvas.width = 32;
  canvas.height = 48;
  const ctx = canvas.getContext('2d')!;
  ctx.imageSmoothingEnabled = false;

  // Ground shadow
  ctx.fillStyle = 'rgba(0, 0, 0, 0.45)';
  ctx.fillRect(8, 44, 16, 3);

  const dir = facing === 'right' ? 1 : -1;

  if (state === 'paused') {
    const oy = frame === 1 || frame === 2 ? 3 : 2;
    px(ctx, 10, 32, 12, 8, '#090b0e');
    px(ctx, 11, 32, 5, 7, app.garmentShadow);
    px(ctx, 16, 32, 5, 7, app.garmentShadow);
    px(ctx, 10, 40, 5, 4, '#090b0e');
    px(ctx, 17, 40, 5, 4, '#090b0e');
    drawTorso(ctx, app, oy);
    px(ctx, 7, 24 + oy, 4, 5, app.garmentBase);
    px(ctx, 21, 24 + oy, 4, 5, app.garmentBase);
    drawHead(ctx, app, oy + 1, facing, true);
    return canvas;
  }

  if (state === 'typing') {
    const bob = frame === 2 ? 1 : 0;
    const lh = frame % 2 === 0 ? 27 : 26;
    const rh = frame % 2 === 1 ? 27 : 26;

    px(ctx, 10, 31, 12, 10, '#090b0e');
    px(ctx, 11, 31, 5, 9, app.garmentBase);
    px(ctx, 16, 31, 5, 9, app.garmentShadow);
    px(ctx, 10, 41, 5, 4, '#090b0e');
    px(ctx, 17, 41, 5, 4, '#090b0e');
    px(ctx, 11, 41, 2, 1, '#475569');
    px(ctx, 18, 41, 2, 1, '#475569');

    drawTorso(ctx, app, bob);

    px(ctx, 6, 19 + bob, 3, 8, app.garmentBase);
    px(ctx, 6, lh, 3, 2, app.skin);
    px(ctx, 23, 19 + bob, 3, 8, app.garmentBase);
    px(ctx, 23, rh, 3, 2, app.skin);

    drawHead(ctx, app, bob, facing, false);
    return canvas;
  }

  if (state === 'walking') {
    const stride = frame === 1 ? 2 : frame === 3 ? -2 : 0;
    const bob = frame === 1 || frame === 3 ? -1 : 0;

    px(ctx, 11 + stride, 31 + bob, 4, 11, app.garmentBase);
    px(ctx, 17 - stride, 31 + bob, 4, 11, app.garmentShadow);
    px(ctx, 10 + stride, 42 + bob, 5, 3, '#090b0e');
    px(ctx, 17 - stride, 42 + bob, 5, 3, '#090b0e');
    px(ctx, 11 + stride, 42 + bob, 2, 1, '#64748b');
    px(ctx, 18 - stride, 42 + bob, 2, 1, '#64748b');

    drawTorso(ctx, app, bob);

    const arm = frame === 1 ? -2 : frame === 3 ? 2 : 0;
    px(ctx, 6, 19 + bob + arm, 3, 9, app.garmentBase);
    px(ctx, 6, 28 + bob + arm, 3, 2, app.skin);
    px(ctx, 23, 19 + bob - arm, 3, 9, app.garmentBase);
    px(ctx, 23, 28 + bob - arm, 3, 2, app.skin);

    drawHead(ctx, app, bob, facing, false);
    return canvas;
  }

  if (state === 'pointing') {
    const nod = frame === 1 || frame === 2 ? 1 : 0;
    const reach = frame === 1 || frame === 2 ? 2 : 0;

    px(ctx, 11, 31, 4, 11, app.garmentBase);
    px(ctx, 17, 31, 4, 11, app.garmentShadow);
    px(ctx, 10, 42, 5, 3, '#090b0e');
    px(ctx, 17, 42, 5, 3, '#090b0e');

    drawTorso(ctx, app, nod);

    if (dir > 0) {
      px(ctx, 6, 19 + nod, 3, 9, app.garmentBase);
      px(ctx, 6, 28 + nod, 3, 2, app.skin);
      px(ctx, 23, 19 + nod, 5 + reach, 3, app.garmentHighlight);
      px(ctx, 28 + reach, 19 + nod, 2, 2, app.skin);
    } else {
      px(ctx, 23, 19 + nod, 3, 9, app.garmentBase);
      px(ctx, 23, 28 + nod, 3, 2, app.skin);
      px(ctx, 5 - reach, 19 + nod, 4 + reach, 3, app.garmentHighlight);
      px(ctx, 2 - reach, 19 + nod, 2, 2, app.skin);
    }

    drawHead(ctx, app, nod, facing, false);
    return canvas;
  }

  // celebrating
  const jump = frame === 1 ? -2 : frame === 2 ? -3 : frame === 3 ? -1 : 0;
  px(ctx, 11, 31 + jump, 4, 11, app.garmentBase);
  px(ctx, 17, 31 + jump, 4, 11, app.garmentShadow);
  px(ctx, 10, 42 + jump, 5, 3, '#090b0e');
  px(ctx, 17, 42 + jump, 5, 3, '#090b0e');

  drawTorso(ctx, app, jump);

  const armUp = frame === 1 || frame === 2 ? -2 : 0;
  px(ctx, 5, 12 + jump + armUp, 3, 8, app.garmentHighlight);
  px(ctx, 5, 10 + jump + armUp, 3, 2, app.skin);
  px(ctx, 24, 12 + jump + armUp, 3, 8, app.garmentHighlight);
  px(ctx, 24, 10 + jump + armUp, 3, 2, app.skin);

  drawHead(ctx, app, jump, facing, false);
  return canvas;
}

export function getAgentSprite(
  agentId: string,
  index: number,
  state: SpriteState,
  frame: number,
  facing: FacingDir,
  officeAccent?: string
): { canvas: HTMLCanvasElement; appearance: AgentAppearance } {
  const app = resolveAgentAppearance(agentId, index, officeAccent);
  const f = ((frame % 4) + 4) % 4;
  const key = `${agentId}:${index}:${officeAccent || ''}:${state}:${f}:${facing}`;
  let cached = spriteCache.get(key);
  if (!cached) {
    cached = renderSpriteFrame(app, state, f, facing);
    spriteCache.set(key, cached);
  }
  return { canvas: cached, appearance: app };
}
