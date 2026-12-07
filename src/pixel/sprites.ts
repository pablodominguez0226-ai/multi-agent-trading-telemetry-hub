export type SpriteState =
  | "typing"
  | "walking"
  | "pointing"
  | "celebrating"
  | "paused";

export type FacingDir = "left" | "right";

export interface TiePalette {
  name: string;
  main: string;
  shade: string;
  highlight: string;
}

export interface AgentAppearance {
  tie: TiePalette;
  skin: string;
  skinShade: string;
  hair: string;
  hairHighlight: string;
  hairStyle: "parted" | "spiky" | "slick" | "bob";
  glasses: boolean;
  suit: string;
  suitBase: string;
  suitHighlight: string;
  suitShadow: string;
  shirt: string;
  shirtShade: string;
}

export interface AgentIdentityLike {
  id?: string | null;
  role?: string | null;
  name?: string | null;
  accent?: string | null;
}

const SKIN_TONES = [
  { skin: "#f1c29b", skinShade: "#d19a72" },
  { skin: "#e5b088", skinShade: "#c48a62" },
  { skin: "#c98b5f", skinShade: "#a26a44" },
  { skin: "#f6cfb0", skinShade: "#d9a986" },
];

const HAIR_TONES = [
  { hair: "#1f1b24", hairHighlight: "#3b3546" },
  { hair: "#3d2618", hairHighlight: "#613f29" },
  { hair: "#141821", hairHighlight: "#2f394c" },
  { hair: "#5c4128", hairHighlight: "#876340" },
];

const HAIR_STYLES: AgentAppearance["hairStyle"][] = [
  "parted",
  "spiky",
  "slick",
  "bob",
];

const TIE_PALETTES: TiePalette[] = [
  { name: "Dorada", main: "#fbbf24", shade: "#b45309", highlight: "#fef08a" },
  { name: "Esmeralda", main: "#10b981", shade: "#047857", highlight: "#6ee7b7" },
  { name: "Azul Cobalto", main: "#3b82f6", shade: "#1d4ed8", highlight: "#93c5fd" },
  { name: "Roja", main: "#ef4444", shade: "#b91c1c", highlight: "#fca5a5" },
];

const SUIT_VARIANTS = [
  { suitBase: "#1c2233", suitHighlight: "#2c364f", suitShadow: "#101420" },
  { suitBase: "#19202e", suitHighlight: "#273247", suitShadow: "#0e131d" },
  { suitBase: "#202330", suitHighlight: "#31364a", suitShadow: "#13151e" },
  { suitBase: "#18212b", suitHighlight: "#253444", suitShadow: "#0d131a" },
];

export const DEFAULT_AGENT_APPEARANCE: AgentAppearance = {
  tie: TIE_PALETTES[0],
  skin: SKIN_TONES[0].skin,
  skinShade: SKIN_TONES[0].skinShade,
  hair: HAIR_TONES[0].hair,
  hairHighlight: HAIR_TONES[0].hairHighlight,
  hairStyle: "parted",
  glasses: false,
  suit: SUIT_VARIANTS[0].suitBase,
  suitBase: SUIT_VARIANTS[0].suitBase,
  suitHighlight: SUIT_VARIANTS[0].suitHighlight,
  suitShadow: SUIT_VARIANTS[0].suitShadow,
  shirt: "#f8fafc",
  shirtShade: "#f1f5f9",
};

function buildPaletteEntry(index: number, glasses = false): AgentAppearance {
  const tie = TIE_PALETTES[index % TIE_PALETTES.length] ?? DEFAULT_AGENT_APPEARANCE.tie;
  const skin = SKIN_TONES[index % SKIN_TONES.length] ?? SKIN_TONES[0];
  const hair = HAIR_TONES[index % HAIR_TONES.length] ?? HAIR_TONES[0];
  const hairStyle = HAIR_STYLES[index % HAIR_STYLES.length] ?? "parted";
  const suit = SUIT_VARIANTS[index % SUIT_VARIANTS.length] ?? SUIT_VARIANTS[0];

  return {
    tie,
    skin: skin.skin,
    skinShade: skin.skinShade,
    hair: hair.hair,
    hairHighlight: hair.hairHighlight,
    hairStyle,
    glasses,
    suit: suit.suitBase,
    suitBase: suit.suitBase,
    suitHighlight: suit.suitHighlight,
    suitShadow: suit.suitShadow,
    shirt: DEFAULT_AGENT_APPEARANCE.shirt,
    shirtShade: DEFAULT_AGENT_APPEARANCE.shirtShade,
  };
}

// Keep first 4 entries aligned with Gold, Emerald, Cobalt Blue, and Red ties
export const PALETTE_LIST: AgentAppearance[] = [
  buildPaletteEntry(0, true),
  buildPaletteEntry(1, false),
  buildPaletteEntry(2, false),
  buildPaletteEntry(3, true),
  { ...buildPaletteEntry(4, false), hair: HAIR_TONES[1].hair, hairHighlight: HAIR_TONES[1].hairHighlight, hairStyle: "slick" },
  { ...buildPaletteEntry(5, true), hair: HAIR_TONES[2].hair, hairHighlight: HAIR_TONES[2].hairHighlight, hairStyle: "parted" },
  { ...buildPaletteEntry(6, false), hair: HAIR_TONES[3].hair, hairHighlight: HAIR_TONES[3].hairHighlight, hairStyle: "bob" },
  { ...buildPaletteEntry(7, true), hair: HAIR_TONES[0].hair, hairHighlight: HAIR_TONES[0].hairHighlight, hairStyle: "spiky" },
];

const AGENT_APPEARANCE_BY_KEY: Record<string, AgentAppearance> = {
  radar_quant: PALETTE_LIST[0],
  gold_macro: PALETTE_LIST[1],
  btc_offline: PALETTE_LIST[2],
  risk_guardian: PALETTE_LIST[3],
  "order blocks & m15/h1": PALETTE_LIST[0],
  "dxy, us10y 1h & news shield": PALETTE_LIST[1],
  "quant specialist": PALETTE_LIST[2],
};

function sanitizeAppearance(candidate?: Partial<AgentAppearance> | null): AgentAppearance {
  const safe = candidate ?? DEFAULT_AGENT_APPEARANCE;
  return {
    tie: {
      name: safe?.tie?.name ?? DEFAULT_AGENT_APPEARANCE.tie.name,
      main: safe?.tie?.main ?? DEFAULT_AGENT_APPEARANCE.tie.main,
      shade: safe?.tie?.shade ?? DEFAULT_AGENT_APPEARANCE.tie.shade,
      highlight: safe?.tie?.highlight ?? DEFAULT_AGENT_APPEARANCE.tie.highlight,
    },
    skin: safe?.skin ?? DEFAULT_AGENT_APPEARANCE.skin,
    skinShade: safe?.skinShade ?? DEFAULT_AGENT_APPEARANCE.skinShade,
    hair: safe?.hair ?? DEFAULT_AGENT_APPEARANCE.hair,
    hairHighlight: safe?.hairHighlight ?? DEFAULT_AGENT_APPEARANCE.hairHighlight,
    hairStyle: safe?.hairStyle ?? DEFAULT_AGENT_APPEARANCE.hairStyle,
    glasses: typeof safe?.glasses === "boolean" ? safe.glasses : DEFAULT_AGENT_APPEARANCE.glasses,
    suit: safe?.suit ?? safe?.suitBase ?? DEFAULT_AGENT_APPEARANCE.suit,
    suitBase: safe?.suitBase ?? safe?.suit ?? DEFAULT_AGENT_APPEARANCE.suitBase,
    suitHighlight: safe?.suitHighlight ?? DEFAULT_AGENT_APPEARANCE.suitHighlight,
    suitShadow: safe?.suitShadow ?? DEFAULT_AGENT_APPEARANCE.suitShadow,
    shirt: safe?.shirt ?? DEFAULT_AGENT_APPEARANCE.shirt,
    shirtShade: safe?.shirtShade ?? DEFAULT_AGENT_APPEARANCE.shirtShade,
  };
}

export function resolveAgentAppearance(
  agent?: AgentIdentityLike | string | null,
  index = 0
): AgentAppearance {
  const agentObj: AgentIdentityLike =
    typeof agent === "string" ? { id: agent } : agent ?? {};
  const idKey = String(agentObj?.id ?? "").trim().toLowerCase();
  const roleKey = String(agentObj?.role ?? "").trim().toLowerCase();

  const exactMatch =
    (idKey ? AGENT_APPEARANCE_BY_KEY[idKey] : undefined) ??
    (roleKey ? AGENT_APPEARANCE_BY_KEY[roleKey] : undefined);

  const safeIndex = Number.isFinite(index) ? Math.abs(Math.trunc(index)) : 0;
  const paletteMatch =
    PALETTE_LIST.length > 0
      ? PALETTE_LIST[safeIndex % PALETTE_LIST.length]
      : DEFAULT_AGENT_APPEARANCE;

  const base = sanitizeAppearance(exactMatch ?? paletteMatch ?? DEFAULT_AGENT_APPEARANCE);
  if (idKey.includes("audit") || idKey.includes("risk") || roleKey.includes("audit") || roleKey.includes("risk")) {
    return { ...base, glasses: true };
  }
  return base;
}

export function getAgentAppearance(agentId: string, index: number): AgentAppearance {
  return resolveAgentAppearance({ id: agentId }, index);
}

const spriteCache = new Map<string, HTMLCanvasElement>();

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

function drawHead(
  ctx: CanvasRenderingContext2D,
  rawApp: Partial<AgentAppearance> | undefined,
  ox: number,
  oy: number,
  facing: FacingDir,
  sleeping: boolean
) {
  const app = sanitizeAppearance(rawApp);
  const hairColor = app?.hair ?? DEFAULT_AGENT_APPEARANCE.hair;
  const hairHighlight = app?.hairHighlight ?? DEFAULT_AGENT_APPEARANCE.hairHighlight;
  const hairStyle = app?.hairStyle ?? DEFAULT_AGENT_APPEARANCE.hairStyle;
  const skinColor = app?.skin ?? DEFAULT_AGENT_APPEARANCE.skin;
  const skinShade = app?.skinShade ?? DEFAULT_AGENT_APPEARANCE.skinShade;
  const dir = facing === "right" ? 1 : -1;

  // Outline / back hair silhouette
  px(ctx, ox + 10, oy + 3, 12, 13, "#090c12");
  px(ctx, ox + 9, oy + 5, 14, 10, "#090c12");

  // Face base
  px(ctx, ox + 11, oy + 6, 10, 9, skinColor);
  // Jawline & ear shading
  px(ctx, ox + 11, oy + 14, 10, 1, skinShade);
  if (dir > 0) {
    px(ctx, ox + 10, oy + 10, 1, 3, skinShade);
  } else {
    px(ctx, ox + 21, oy + 10, 1, 3, skinShade);
  }

  // Hair styles (16-bit executive silhouettes)
  if (hairStyle === "parted") {
    px(ctx, ox + 10, oy + 3, 12, 4, hairColor);
    px(ctx, ox + 12, oy + 3, 6, 1, hairHighlight);
    px(ctx, ox + (dir > 0 ? 10 : 19), oy + 6, 3, 4, hairColor);
    px(ctx, ox + 11, oy + 6, 10, 1, hairColor);
  } else if (hairStyle === "spiky") {
    px(ctx, ox + 10, oy + 4, 12, 3, hairColor);
    px(ctx, ox + 11, oy + 2, 2, 2, hairColor);
    px(ctx, ox + 15, oy + 1, 3, 3, hairHighlight);
    px(ctx, ox + 19, oy + 2, 2, 2, hairColor);
    px(ctx, ox + (dir > 0 ? 10 : 20), oy + 6, 2, 3, hairColor);
  } else if (hairStyle === "slick") {
    px(ctx, ox + 10, oy + 3, 12, 3, hairColor);
    px(ctx, ox + 11, oy + 2, 10, 2, hairColor);
    px(ctx, ox + 13, oy + 3, 6, 1, hairHighlight);
    px(ctx, ox + (dir > 0 ? 10 : 20), oy + 6, 2, 4, hairColor);
  } else {
    // bob
    px(ctx, ox + 10, oy + 3, 12, 4, hairColor);
    px(ctx, ox + 9, oy + 6, 2, 8, hairColor);
    px(ctx, ox + 21, oy + 6, 2, 8, hairColor);
    px(ctx, ox + 12, oy + 4, 7, 1, hairHighlight);
  }

  // Eyes (shifted slightly toward facing direction)
  const eyeShift = dir > 0 ? 1 : -1;
  const eyeLeftX = 13 + eyeShift;
  const eyeRightX = 17 + eyeShift;
  if (sleeping) {
    // Closed eyes
    px(ctx, ox + eyeLeftX, oy + 10, 2, 1, "#1e293b");
    px(ctx, ox + eyeRightX, oy + 10, 2, 1, "#1e293b");
  } else {
    px(ctx, ox + eyeLeftX, oy + 9, 2, 2, "#0f172a");
    px(ctx, ox + eyeRightX, oy + 9, 2, 2, "#0f172a");
    // 1px eye specular glint
    px(ctx, ox + eyeLeftX, oy + 9, 1, 1, "#f8fafc");
    px(ctx, ox + eyeRightX, oy + 9, 1, 1, "#f8fafc");
  }

  // Optional analyst glasses
  if (app?.glasses && !sleeping) {
    px(ctx, ox + eyeLeftX - 1, oy + 8, 4, 1, "#94a3b8");
    px(ctx, ox + eyeRightX - 1, oy + 8, 4, 1, "#94a3b8");
    px(ctx, ox + eyeLeftX + 3, oy + 9, 1, 1, "#cbd5e1");
    px(ctx, ox + eyeLeftX - 1, oy + 11, 4, 1, "#64748b");
    px(ctx, ox + eyeRightX - 1, oy + 11, 4, 1, "#64748b");
  }

  // Mouth / subtle expression
  px(ctx, ox + 15 + eyeShift, oy + 13, 2, 1, sleeping ? "#b47b56" : "#9a5f42");
}

function drawTorsoAndTie(
  ctx: CanvasRenderingContext2D,
  rawApp: Partial<AgentAppearance> | undefined,
  ox: number,
  oy: number
) {
  const app = sanitizeAppearance(rawApp);
  const skinShade = app?.skinShade ?? DEFAULT_AGENT_APPEARANCE.skinShade;
  const suitBase = app?.suitBase ?? app?.suit ?? DEFAULT_AGENT_APPEARANCE.suitBase;
  const suitHighlight = app?.suitHighlight ?? DEFAULT_AGENT_APPEARANCE.suitHighlight;
  const suitShadow = app?.suitShadow ?? DEFAULT_AGENT_APPEARANCE.suitShadow;
  const shirt = app?.shirt ?? DEFAULT_AGENT_APPEARANCE.shirt;
  const shirtShade = app?.shirtShade ?? DEFAULT_AGENT_APPEARANCE.shirtShade;
  const tieMain = app?.tie?.main ?? DEFAULT_AGENT_APPEARANCE.tie.main;
  const tieShade = app?.tie?.shade ?? DEFAULT_AGENT_APPEARANCE.tie.shade;
  const tieHighlight = app?.tie?.highlight ?? DEFAULT_AGENT_APPEARANCE.tie.highlight;

  // Neck
  px(ctx, ox + 14, oy + 15, 4, 2, skinShade);

  // Dark tailored suit jacket outline & body
  px(ctx, ox + 8, oy + 17, 16, 15, "#080b10");
  px(ctx, ox + 9, oy + 18, 14, 13, suitBase);

  // Shoulder & lapel highlights
  px(ctx, ox + 9, oy + 18, 14, 2, suitHighlight);
  px(ctx, ox + 12, oy + 18, 2, 6, suitShadow);
  px(ctx, ox + 18, oy + 18, 2, 6, suitShadow);
  px(ctx, ox + 13, oy + 19, 1, 5, suitHighlight);
  px(ctx, ox + 18, oy + 19, 1, 5, suitHighlight);

  // Crisp white dress shirt V-placket
  px(ctx, ox + 13, oy + 17, 6, 2, shirt);
  px(ctx, ox + 14, oy + 19, 4, 6, shirtShade);
  px(ctx, ox + 15, oy + 25, 2, 3, "#cbd5e1");

  // Distinctive colored tie (knot + blade + highlight + tip)
  px(ctx, ox + 15, oy + 18, 2, 2, tieShade);
  px(ctx, ox + 15, oy + 18, 1, 1, tieHighlight);
  px(ctx, ox + 15, oy + 20, 2, 8, tieMain);
  px(ctx, ox + 15, oy + 21, 1, 5, tieHighlight);
  px(ctx, ox + 15, oy + 28, 2, 1, tieShade);

  // Suit button & belt buckle
  px(ctx, ox + 15, oy + 29, 2, 1, "#64748b");
  px(ctx, ox + 10, oy + 30, 12, 1, suitShadow);
}

function drawAuraSparkles(
  ctx: CanvasRenderingContext2D,
  frame: number,
  ox: number,
  oy: number
) {
  const sparkCoords = [
    [4, 12 - frame * 2],
    [26, 16 - ((frame + 1) % 4) * 2],
    [6, 30 - ((frame + 2) % 4) * 2],
    [25, 28 - ((frame + 3) % 4) * 2],
    [15, 2 - (frame % 2)],
  ];
  for (let i = 0; i < sparkCoords.length; i++) {
    const [sx, sy] = sparkCoords[i];
    if (sy < 0 || sy > 45) continue;
    px(ctx, ox + sx, oy + sy, 2, 2, i % 2 === 0 ? "#34d399" : "#a7f3d0");
    px(ctx, ox + sx, oy + sy - 1, 1, 1, "#10b981");
  }
}

function renderSpriteFrame(
  rawApp: Partial<AgentAppearance> | undefined,
  state: SpriteState,
  frame: number,
  facing: FacingDir
): HTMLCanvasElement {
  const app = sanitizeAppearance(rawApp);
  const suitBase = app?.suitBase ?? app?.suit ?? DEFAULT_AGENT_APPEARANCE.suitBase;
  const suitHighlight = app?.suitHighlight ?? DEFAULT_AGENT_APPEARANCE.suitHighlight;
  const suitShadow = app?.suitShadow ?? DEFAULT_AGENT_APPEARANCE.suitShadow;
  const skinColor = app?.skin ?? DEFAULT_AGENT_APPEARANCE.skin;
  const shirtColor = app?.shirt ?? DEFAULT_AGENT_APPEARANCE.shirt;

  const canvas = document.createElement("canvas");
  canvas.width = 32;
  canvas.height = 48;
  const ctx = canvas.getContext("2d")!;
  ctx.imageSmoothingEnabled = false;

  // Ground shadow
  ctx.fillStyle = "rgba(0,0,0,0.42)";
  ctx.fillRect(8, 44, 16, 3);

  const dir = facing === "right" ? 1 : -1;

  if (state === "paused") {
    // Slumped/resting sleeping quant at desk
    const breathe = frame === 1 || frame === 2 ? 1 : 0;
    const oy = 3 + breathe;
    // Seated legs tucked
    px(ctx, 10, 32, 12, 8, "#080b10");
    px(ctx, 11, 32, 5, 7, suitShadow);
    px(ctx, 16, 32, 5, 7, suitShadow);
    px(ctx, 10, 40, 5, 4, "#090c12");
    px(ctx, 17, 40, 5, 4, "#090c12");
    drawTorsoAndTie(ctx, app, 0, oy);
    // Resting arms folded
    px(ctx, 7, 24 + oy, 4, 5, suitBase);
    px(ctx, 21, 24 + oy, 4, 5, suitBase);
    px(ctx, 8, 28 + oy, 16, 2, shirtColor);
    drawHead(ctx, app, 0, oy + 1, facing, true);
    return canvas;
  }

  if (state === "typing") {
    const headBob = frame === 2 ? 1 : 0;
    const leftHandY = frame % 2 === 0 ? 27 : 26;
    const rightHandY = frame % 2 === 1 ? 27 : 26;

    // Seated trousers + shoes
    px(ctx, 10, 31, 12, 10, "#080b10");
    px(ctx, 11, 31, 5, 9, suitBase);
    px(ctx, 16, 31, 5, 9, suitShadow);
    px(ctx, 10, 41, 5, 4, "#090c12");
    px(ctx, 17, 41, 5, 4, "#090c12");
    px(ctx, 11, 41, 2, 1, "#475569");
    px(ctx, 18, 41, 2, 1, "#475569");

    drawTorsoAndTie(ctx, app, 0, headBob);

    // Left arm + cuff + typing hand
    px(ctx, 6, 19 + headBob, 3, 8, suitBase);
    px(ctx, 6, 26, 3, 1, shirtColor);
    px(ctx, 6, leftHandY, 3, 2, skinColor);

    // Right arm + cuff + typing hand
    px(ctx, 23, 19 + headBob, 3, 8, suitBase);
    px(ctx, 23, 26, 3, 1, shirtColor);
    px(ctx, 23, rightHandY, 3, 2, skinColor);

    drawHead(ctx, app, 0, headBob, facing, false);
    return canvas;
  }

  if (state === "walking") {
    const stride = frame === 1 ? 2 : frame === 3 ? -2 : 0;
    const bob = frame === 1 || frame === 3 ? -1 : 0;

    // Animated legs
    px(ctx, 11 + stride, 31 + bob, 4, 11, suitBase);
    px(ctx, 17 - stride, 31 + bob, 4, 11, suitShadow);
    // Shoes
    px(ctx, 10 + stride, 42 + bob, 5, 3, "#090c12");
    px(ctx, 17 - stride, 42 + bob, 5, 3, "#090c12");
    px(ctx, 11 + stride, 42 + bob, 2, 1, "#475569");
    px(ctx, 18 - stride, 42 + bob, 2, 1, "#475569");

    drawTorsoAndTie(ctx, app, 0, bob);

    // Swinging arms
    const armSwing = frame === 1 ? -2 : frame === 3 ? 2 : 0;
    px(ctx, 6, 19 + bob + armSwing, 3, 9, suitBase);
    px(ctx, 6, 28 + bob + armSwing, 3, 1, shirtColor);
    px(ctx, 6, 29 + bob + armSwing, 3, 2, skinColor);

    px(ctx, 23, 19 + bob - armSwing, 3, 9, suitBase);
    px(ctx, 23, 28 + bob - armSwing, 3, 1, shirtColor);
    px(ctx, 23, 29 + bob - armSwing, 3, 2, skinColor);

    drawHead(ctx, app, 0, bob, facing, false);
    return canvas;
  }

  if (state === "pointing") {
    const nod = frame === 1 || frame === 2 ? 1 : 0;
    const pointReach = frame === 1 || frame === 2 ? 2 : 0;

    // Standing trousers + shoes
    px(ctx, 11, 31, 4, 11, suitBase);
    px(ctx, 17, 31, 4, 11, suitShadow);
    px(ctx, 10, 42, 5, 3, "#090c12");
    px(ctx, 17, 42, 5, 3, "#090c12");
    px(ctx, 11, 42, 2, 1, "#475569");
    px(ctx, 18, 42, 2, 1, "#475569");

    drawTorsoAndTie(ctx, app, 0, nod);

    if (dir > 0) {
      // Left arm relaxed
      px(ctx, 6, 19 + nod, 3, 9, suitBase);
      px(ctx, 6, 28 + nod, 3, 1, shirtColor);
      px(ctx, 6, 29 + nod, 3, 2, skinColor);
      // Right arm pointing forward
      px(ctx, 23, 19 + nod, 5 + pointReach, 3, suitHighlight);
      px(ctx, 28 + pointReach, 19 + nod, 1, 3, shirtColor);
      px(ctx, 29 + pointReach, 19 + nod, 2, 2, skinColor);
    } else {
      // Right arm relaxed
      px(ctx, 23, 19 + nod, 3, 9, suitBase);
      px(ctx, 23, 28 + nod, 3, 1, shirtColor);
      px(ctx, 23, 29 + nod, 3, 2, skinColor);
      // Left arm pointing forward (clamped inside 32px canvas)
      px(ctx, 5 - pointReach, 19 + nod, 4 + pointReach, 3, suitHighlight);
      px(ctx, 4 - pointReach, 19 + nod, 1, 3, shirtColor);
      px(ctx, 2 - pointReach, 19 + nod, 2, 2, skinColor);
    }

    drawHead(ctx, app, 0, nod, facing, false);
    return canvas;
  }

  // celebrating (SHIELD / WON emerald green aura + victory jump!)
  const jump = frame === 1 ? -2 : frame === 2 ? -3 : frame === 3 ? -1 : 0;

  // Emerald aura glow under & behind sprite
  ctx.fillStyle = "rgba(16, 185, 129, 0.28)";
  ctx.fillRect(5, 8 + jump, 22, 36);
  ctx.fillStyle = "rgba(52, 211, 153, 0.45)";
  ctx.fillRect(7, 43, 18, 3);

  // Legs
  px(ctx, 11, 31 + jump, 4, 11, suitBase);
  px(ctx, 17, 31 + jump, 4, 11, suitShadow);
  px(ctx, 10, 42 + jump, 5, 3, "#090c12");
  px(ctx, 17, 42 + jump, 5, 3, "#090c12");

  drawTorsoAndTie(ctx, app, 0, jump);

  // Both arms raised in celebration
  const armUp = frame === 1 || frame === 2 ? -2 : 0;
  px(ctx, 5, 12 + jump + armUp, 3, 8, suitHighlight);
  px(ctx, 5, 11 + jump + armUp, 3, 1, shirtColor);
  px(ctx, 5, 9 + jump + armUp, 3, 2, skinColor);

  px(ctx, 24, 12 + jump + armUp, 3, 8, suitHighlight);
  px(ctx, 24, 11 + jump + armUp, 3, 1, shirtColor);
  px(ctx, 24, 9 + jump + armUp, 3, 2, skinColor);

  drawHead(ctx, app, 0, jump, facing, false);
  drawAuraSparkles(ctx, frame, 0, jump);
  return canvas;
}

export function getAgentSpriteCanvas(
  agentOrId: AgentIdentityLike | string,
  index: number,
  state: SpriteState,
  frame: number,
  facing: FacingDir
): { canvas: HTMLCanvasElement; appearance: AgentAppearance } {
  const agentObj: AgentIdentityLike =
    typeof agentOrId === "string" ? { id: agentOrId } : agentOrId ?? {};
  const safeId = String(agentObj?.id ?? "agent");
  const safeRole = String(agentObj?.role ?? "");
  const safeIndex = Number.isFinite(index) ? Math.abs(Math.trunc(index)) : 0;
  const appearance = resolveAgentAppearance(agentObj, safeIndex);
  const f = ((frame % 4) + 4) % 4;
  const key = `${safeId}:${safeRole}:${safeIndex}:${state}:${f}:${facing}`;
  let cached = spriteCache.get(key);
  if (!cached) {
    cached = renderSpriteFrame(appearance, state, f, facing);
    spriteCache.set(key, cached);
  }
  return { canvas: cached, appearance };
}
