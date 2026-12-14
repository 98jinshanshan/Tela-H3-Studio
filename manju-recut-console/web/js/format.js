/* 纯格式化函数：无 DOM 依赖，可被 node --test 直接覆盖。 */

export function num(value, digits = 2) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return value.toFixed(digits);
}

export function seconds(value, digits = 3) {
  return `${num(value, digits)}s`;
}

export function clock(value) {
  if (typeof value !== "number" || Number.isNaN(value) || value < 0) return "—";
  const total = Math.round(value * 10) / 10;
  const minutes = Math.floor(total / 60);
  const rest = total - minutes * 60;
  return `${minutes}:${rest.toFixed(1).padStart(4, "0")}`;
}

export function ratio(value) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return `${Math.round(value * 100)}%`;
}

export function deltaMs(value) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  const rounded = Math.round(value);
  return `${rounded > 0 ? "+" : ""}${rounded}ms`;
}

/** 目标能量曲线 → 归一化柱高（0–100），用于 CSS 柱状图。 */
export function energyHeights(values, ceiling = 1) {
  if (!Array.isArray(values) || !values.length) return [];
  const max = Math.max(ceiling, ...values.map((v) => (typeof v === "number" ? v : 0)));
  return values.map((v) => {
    const safe = typeof v === "number" && !Number.isNaN(v) ? v : 0;
    return Math.max(8, Math.round((safe / max) * 100));
  });
}

/** 把「未解析时刻」的事件数与总事件数压成一句人话。 */
export function unresolvedSummary(items) {
  const list = Array.isArray(items) ? items : [];
  const bad = list.filter((item) => item && (item.t0 === null || item.t0 === undefined)).length;
  return { unresolved: bad, total: list.length };
}
