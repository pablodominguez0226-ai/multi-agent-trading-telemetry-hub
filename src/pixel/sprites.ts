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
  suitBase: string;
  suitHighlight: string;
  suitShadow: string;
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

export function getAgentAppearance(agentId: string, index: number): AgentAppearance {
  let hash = index * 31;
  for (let i = 0; i < agentId.length; i++) {
    hash = (hash * 33 + agentId.charCodeAt(i)) >>> 0;
  }

  // Ensure the first 4 agents always showcase Gold, Emerald, Cobalt Blue, and Red ties cleanly
  const tie = TIE_PALETTES[index % TIE_PALETTES.length];
  const skin = SKIN_TONES[(index + (hash % 2)) % SKIN_TONES.length];
  const hair = HAIR_TONES[(index + (hash >> 2)) % HAIR_TONES.length];
  const hairStyle = HAIR_STYLES[index % HAIR_STYLES.length];
  const suit = SUIT_VARIANTS[index % SUIT_VARIANTS.length];
  const glasses = index % 3 === 0 || agentId.includes("audit") || agentId.includes("risk");

  return {
    tie,
    skin: skin.skin,
    skinShade: skin.skinShade,
    hair: hair.hair,
    hairHighlight: hair.hairHighlight,
    hairStyle,
    glasses,
    suitBase: suit.suitBase,
    suitHighlight: suit.suitHighlight,
    suitShadow: suit.suitShadow,
  };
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
  app: AgentAppearance,
  ox: number,
  oy: number,
  facing: FacingDir,
  sleeping: boolean
) {
  const dir = facing === "right" ? 1 : -1;

  // Outline / back hair silhouette
  px(ctx, ox + 10, oy + 3, 12, 13, "#090c12");
  px(ctx, ox + 9, oy + 5, 14, 10, "#090c12");

  // Face base
  px(ctx, ox + 11, oy + 6, 10, 9, app.skin);
  // Jawline & ear shading
  px(ctx, ox + 11, oy + 14, 10, 1, app.skinShade);
  if (dir > 0) {
    px(ctx, ox + 10, oy + 10, 1, 3, app.skinShade);
  } else {
    px(ctx, ox + 21, oy + 10, 1, 3, app.skinShade);
  }

  // Hair styles (16-bit executive silhouettes)
  if (app.hairStyle === "parted") {
    px(ctx, ox + 10, oy + 3, 12, 4, app.hair);
    px(ctx, ox + 12, oy + 3, 6, 1, app.hairHighlight);
    px(ctx, ox + (dir > 0 ? 10 : 19), oy + 6, 3, 4, app.hair);
    px(ctx, ox + 11, oy + 6, 10, 1, app.hair);
  } else if (app.hairStyle === "spiky") {
    px(ctx, ox + 10, oy + 4, 12, 3, app.hair);
    px(ctx, ox + 11, oy + 2, 2, 2, app.hair);
    px(ctx, ox + 15, oy + 1, 3, 3, app.hairHighlight);
    px(ctx, ox + 19, oy + 2, 2, 2, app.hair);
    px(ctx, ox + (dir > 0 ? 10 : 20), oy + 6, 2, 3, app.hair);
  } else if (app.hairStyle === "slick") {
    px(ctx, ox + 10, oy + 3, 12, 3, app.hair);
    px(ctx, ox + 11, oy + 2, 10, 2, app.hair);
    px(ctx, ox + 13, oy + 3, 6, 1, app.hairHighlight);
    px(ctx, ox + (dir > 0 ? 10 : 20), oy + 6, 2, 4, app.hair);
  } else {
    // bob
    px(ctx, ox + 10, oy + 3, 12, 4, app.hair);
    px(ctx, ox + 9, oy + 6, 2, 8, app.hair);
    px(ctx, ox + 21, oy + 6, 2, 8, app.hair);
    px(ctx, ox + 12, oy + 4, 7, 1, app.hairHighlight);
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
  if (app.glasses && !sleeping) {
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
  app: AgentAppearance,
  ox: number,
  oy: number
) {
  // Neck
  px(ctx, ox + 14, oy + 15, 4, 2, app.skinShade);

  // Dark tailored suit jacket outline & body
  px(ctx, ox + 8, oy + 17, 16, 15, "#080b10");
  px(ctx, ox + 9, oy + 18, 14, 13, app.suitBase);

  // Shoulder & lapel highlights
  px(ctx, ox + 9, oy + 18, 14, 2, app.suitHighlight);
  px(ctx, ox + 12, oy + 18, 2, 6, app.suitShadow);
  px(ctx, ox + 18, oy + 18, 2, 6, app.suitShadow);
  px(ctx, ox + 13, oy + 19, 1, 5, app.suitHighlight);
  px(ctx, ox + 18, oy + 19, 1, 5, app.suitHighlight);

  // Crisp white dress shirt V-placket
  px(ctx, ox + 13, oy + 17, 6, 2, "#f8fafc");
  px(ctx, ox + 14, oy + 19, 4, 6, "#f1f5f9");
  px(ctx, ox + 15, oy + 25, 2, 3, "#cbd5e1");

  // Distinctive colored tie (knot + blade + highlight + tip)
  px(ctx, ox + 15, oy + 18, 2, 2, app.tie.shade);
  px(ctx, ox + 15, oy + 18, 1, 1, app.tie.highlight);
  px(ctx, ox + 15, oy + 20, 2, 8, app.tie.main);
  px(ctx, ox + 15, oy + 21, 1, 5, app.tie.highlight);
  px(ctx, ox + 15, oy + 28, 2, 1, app.tie.shade);

  // Suit button & belt buckle
  px(ctx, ox + 15, oy + 29, 2, 1, "#64748b");
  px(ctx, ox + 10, oy + 30, 12, 1, app.suitShadow);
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
  app: AgentAppearance,
  state: SpriteState,
  frame: number,
  facing: FacingDir
): HTMLCanvasElement {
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
    px(ctx, 11, 32, 5, 7, app.suitShadow);
    px(ctx, 16, 32, 5, 7, app.suitShadow);
    px(ctx, 10, 40, 5, 4, "#090c12");
    px(ctx, 17, 40, 5, 4, "#090c12");
    drawTorsoAndTie(ctx, app, 0, oy);
    // Resting arms folded
    px(ctx, 7, 24 + oy, 4, 5, app.suitBase);
    px(ctx, 21, 24 + oy, 4, 5, app.suitBase);
    px(ctx, 8, 28 + oy, 16, 2, "#f8fafc");
    drawHead(ctx, app, 0, oy + 1, facing, true);
    return canvas;
  }

  if (state === "typing") {
    const headBob = frame === 2 ? 1 : 0;
    const leftHandY = frame % 2 === 0 ? 27 : 26;
    const rightHandY = frame % 2 === 1 ? 27 : 26;

    // Seated trousers + shoes
    px(ctx, 10, 31, 12, 10, "#080b10");
    px(ctx, 11, 31, 5, 9, app.suitBase);
    px(ctx, 16, 31, 5, 9, app.suitShadow);
    px(ctx, 10, 41, 5, 4, "#090c12");
    px(ctx, 17, 41, 5, 4, "#090c12");
    px(ctx, 11, 41, 2, 1, "#475569");
    px(ctx, 18, 41, 2, 1, "#475569");

    drawTorsoAndTie(ctx, app, 0, headBob);

    // Left arm + cuff + typing hand
    px(ctx, 6, 19 + headBob, 3, 8, app.suitBase);
    px(ctx, 6, 26, 3, 1, "#f8fafc");
    px(ctx, 6, leftHandY, 3, 2, app.skin);

    // Right arm + cuff + typing hand
    px(ctx, 23, 19 + headBob, 3, 8, app.suitBase);
    px(ctx, 23, 26, 3, 1, "#f8fafc");
    px(ctx, 23, rightHandY, 3, 2, app.skin);

    drawHead(ctx, app, 0, headBob, facing, false);
    return canvas;
  }

  if (state === "walking") {
    const stride = frame === 1 ? 2 : frame === 3 ? -2 : 0;
    const bob = frame === 1 || frame === 3 ? -1 : 0;

    // Animated legs
    px(ctx, 11 + stride, 31 + bob, 4, 11, app.suitBase);
    px(ctx, 17 - stride, 31 + bob, 4, 11, app.suitShadow);
    // Shoes
    px(ctx, 10 + stride, 42 + bob, 5, 3, "#090c12");
    px(ctx, 17 - stride, 42 + bob, 5, 3, "#090c12");
    px(ctx, 11 + stride, 42 + bob, 2, 1, "#475569");
    px(ctx, 18 - stride, 42 + bob, 2, 1, "#475569");

    drawTorsoAndTie(ctx, app, 0, bob);

    // Swinging arms
    const armSwing = frame === 1 ? -2 : frame === 3 ? 2 : 0;
    px(ctx, 6, 19 + bob + armSwing, 3, 9, app.suitBase);
    px(ctx, 6, 28 + bob + armSwing, 3, 1, "#f8fafc");
    px(ctx, 6, 29 + bob + armSwing, 3, 2, app.skin);

    px(ctx, 23, 19 + bob - armSwing, 3, 9, app.suitBase);
    px(ctx, 23, 28 + bob - armSwing, 3, 1, "#f8fafc");
    px(ctx, 23, 29 + bob - armSwing, 3, 2, app.skin);

    drawHead(ctx, app, 0, bob, facing, false);
    return canvas;
  }

  if (state === "pointing") {
    const nod = frame === 1 || frame === 2 ? 1 : 0;
    const pointReach = frame === 1 || frame === 2 ? 2 : 0;

    // Standing trousers + shoes
    px(ctx, 11, 31, 4, 11, app.suitBase);
    px(ctx, 17, 31, 4, 11, app.suitShadow);
    px(ctx, 10, 42, 5, 3, "#090c12");
    px(ctx, 17, 42, 5, 3, "#090c12");
    px(ctx, 11, 42, 2, 1, "#475569");
    px(ctx, 18, 42, 2, 1, "#475569");

    drawTorsoAndTie(ctx, app, 0, nod);

    if (dir > 0) {
      // Left arm relaxed
      px(ctx, 6, 19 + nod, 3, 9, app.suitBase);
      px(ctx, 6, 28 + nod, 3, 1, "#f8fafc");
      px(ctx, 6, 29 + nod, 3, 2, app.skin);
      // Right arm pointing forward
      px(ctx, 23, 19 + nod, 5 + pointReach, 3, app.suitHighlight);
      px(ctx, 28 + pointReach, 19 + nod, 1, 3, "#f8fafc");
      px(ctx, 29 + pointReach, 19 + nod, 2, 2, app.skin);
    } else {
      // Right arm relaxed
      px(ctx, 23, 19 + nod, 3, 9, app.suitBase);
      px(ctx, 23, 28 + nod, 3, 1, "#f8fafc");
      px(ctx, 23, 29 + nod, 3, 2, app.skin);
      // Left arm pointing forward
      px(ctx, 4 - pointReach, 19 + nod, 5 + pointReach, 3, app.suitHighlight);
      px(ctx, 3 - pointReach, 19 + nod, 1, 3, "#f8fafc");
      px(ctx, 1 - pointReach, 19 + nod, 2, 2, app.skin);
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
  px(ctx, 11, 31 + jump, 4, 11, app.suitBase);
  px(ctx, 17, 31 + jump, 4, 11, app.suitShadow);
  px(ctx, 10, 42 + jump, 5, 3, "#090c12");
  px(ctx, 17, 42 + jump, 5, 3, "#090c12");

  drawTorsoAndTie(ctx, app, 0, jump);

  // Both arms raised in celebration
  const armUp = frame === 1 || frame === 2 ? -2 : 0;
  px(ctx, 5, 12 + jump + armUp, 3, 8, app.suitHighlight);
  px(ctx, 5, 11 + jump + armUp, 3, 1, "#f8fafc");
  px(ctx, 5, 9 + jump + armUp, 3, 2, app.skin);

  px(ctx, 24, 12 + jump + armUp, 3, 8, app.suitHighlight);
  px(ctx, 24, 11 + jump + armUp, 3, 1, "#f8fafc");
  px(ctx, 24, 9 + jump + armUp, 3, 2, app.skin);

  drawHead(ctx, app, 0, jump, facing, false);
  drawAuraSparkles(ctx, frame, 0, jump);
  return canvas;
}

export function getAgentSpriteCanvas(
  agentId: string,
  index: number,
  state: SpriteState,
  frame: number,
  facing: FacingDir
): { canvas: HTMLCanvasElement; appearance: AgentAppearance } {
  const appearance = getAgentAppearance(agentId, index);
  const f = ((frame % 4) + 4) % 4;
  const key = `${agentId}:${index}:${state}:${f}:${facing}`;
  let cached = spriteCache.get(key);
  if (!cached) {
    cached = renderSpriteFrame(appearance, state, f, facing);
    spriteCache.set(key, cached);
  }
  return { canvas: cached, appearance };
}
