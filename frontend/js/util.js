// Shared formatting and validation helpers.

export function formatNum(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return "0";
  const rounded = Math.round(num * 10000) / 10000;
  return rounded.toLocaleString(undefined, { maximumFractionDigits: 4 });
}

export function cleanNum(value) {
  const num = Number(value);
  if (!Number.isFinite(num)) return 0;
  const rounded = Math.round(num * 10000) / 10000;
  return Object.is(rounded, -0) ? 0 : rounded;
}

export function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function decimalPlaces(str) {
  const s = String(str).trim().toLowerCase();
  if (s.includes("e-")) {
    const [base, exp] = s.split("e-");
    const baseFrac = base.includes(".") ? base.split(".")[1].length : 0;
    return baseFrac + parseInt(exp, 10);
  }
  const parts = s.split(".");
  return parts.length === 2 ? parts[1].length : 0;
}

/**
 * Exact decimal-scaled increment check matching backend Decimal logic.
 */
export function isValidIncrement(rawValue, increment) {
  const trimmed = String(rawValue).trim();
  if (trimmed === "") return true;
  if (!/^-?\d+(\.\d+)?$/.test(trimmed)) return false;

  const val = Number(trimmed);
  const inc = Number(increment);
  if (!Number.isFinite(val) || !Number.isFinite(inc) || inc <= 0) return false;

  const scale = 10 ** Math.max(decimalPlaces(trimmed), decimalPlaces(String(inc)));
  const scaledVal = Math.round(val * scale);
  const scaledInc = Math.round(inc * scale);
  if (scaledInc === 0) return false;
  return scaledVal % scaledInc === 0;
}

export function localTodayIso() {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function shortDayLabel(isoDate) {
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  const dow = dt.toLocaleDateString(undefined, { weekday: "short" }).slice(0, 2);
  return { dow, day: String(d) };
}

export function shortMonthDay(isoDate) {
  const [y, m, d] = isoDate.split("-").map(Number);
  const dt = new Date(y, m - 1, d);
  return dt.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
