export function normalizeUsd(value) {
  const n = Number(value || 0);
  if (!Number.isFinite(n)) return 0;
  const rounded = Math.round(n * 100) / 100;
  return Object.is(rounded, -0) ? 0 : rounded;
}

export function formatPnlUsd(value) {
  const v = normalizeUsd(value);
  if (v > 0) return `+$${v.toFixed(2)}`;
  if (v < 0) return `-$${Math.abs(v).toFixed(2)}`;
  return "$0.00";
}

export function formatPnlPct(value) {
  const v = normalizeUsd(value);
  if (v > 0) return `+${v.toFixed(2)}%`;
  if (v < 0) return `-${Math.abs(v).toFixed(2)}%`;
  return "0.00%";
}

export function getPnlColorClass(value) {
  const v = normalizeUsd(value);
  if (v > 0) return "text-emerald-400";
  if (v < 0) return "text-rose-400";
  return "text-slate-300";
}

export function getPnlBadgeClass(value) {
  const v = normalizeUsd(value);
  if (v > 0) return "border-emerald-500/50 bg-emerald-500/15 text-emerald-300";
  if (v < 0) return "border-rose-500/50 bg-rose-500/15 text-rose-300";
  return "border-slate-600/60 bg-slate-800/70 text-slate-300";
}

export function getPnlHexColor(value) {
  const v = normalizeUsd(value);
  if (v > 0) return "#34d399";
  if (v < 0) return "#f87171";
  return "#cbd5e1";
}
