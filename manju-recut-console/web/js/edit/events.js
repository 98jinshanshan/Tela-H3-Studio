/* A02 / KFN / TRN 事件编辑的纯函数：白名单、数值解析、范围计算。
 *
 * 与后端 `recut/edit.py`（§2.1 白名单 / §3.1 门禁）同源，只做前端能算的那部分：
 * 类型转换、拖拽限位预演、转场上界。真正的裁决永远在后端。
 */

export const KFN_KINDS = ["push_in", "shake", "hold"];
export const TRN_KINDS = ["cut", "dissolve", "fade"];
export const BGM_FIELDS = ["in_s", "out_s", "gain", "fade_in_s", "fade_out_s"];
export const KFN_FIELDS = ["kind", "t", "at", "target", "offset_s", "dur"];
export const TRN_FIELDS = ["kind", "dur"];

export const FIELD_LABELS = {
  in_s: "源入点 in_s",
  out_s: "源出点 out_s",
  gain: "增益 gain",
  fade_in_s: "淡入 fade_in_s",
  fade_out_s: "淡出 fade_out_s",
  kind: "类型 kind",
  t: "时刻 t",
  offset_s: "段内偏移 offset_s",
  dur: "时长 dur",
};

export function parseNumber(value) {
  if (value === "" || value === null || value === undefined) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/** 表单值 → patch；字段白名单之外的一律丢掉（后端还会再拒绝一次）。 */
export function buildPatch(fields, values) {
  const patch = {};
  for (const key of fields) {
    if (!(key in values)) continue;
    if (key === "kind") {
      const kind = String(values.kind || "");
      if (!kind) return { ok: false, error: "kind 不能为空" };
      patch.kind = kind;
      continue;
    }
    const parsed = parseNumber(values[key]);
    if (parsed === null) return { ok: false, error: `${FIELD_LABELS[key] || key} 不是数字` };
    patch[key] = parsed;
  }
  if (!Object.keys(patch).length) return { ok: false, error: "没有可提交的字段" };
  return { ok: true, patch };
}

/** 事件在成片上的起点：显式 t 优先，否则按 at/target + offset_s 解析。 */
export function eventTimeOf(event, units) {
  if (!event) return null;
  if (typeof event.t === "number" && Number.isFinite(event.t)) return event.t;
  if (event.t0 !== undefined && event.t0 !== null) {
    const t0 = Number(event.t0);
    if (Number.isFinite(t0)) return t0;
  }
  const starts = new Map();
  for (const unit of units || []) {
    if (unit && unit.unit_id !== undefined) starts.set(String(unit.unit_id), Number(unit.t0));
    if (unit && unit.lens_id !== undefined) starts.set(String(unit.lens_id), Number(unit.t0));
  }
  for (const key of ["at", "target"]) {
    const ref = event[key];
    if (typeof ref === "string" && starts.has(ref)) {
      return starts.get(ref) + Number(event.offset_s || 0);
    }
  }
  return null;
}

/** A02 段的左右可用边界（上一条的尾 / 下一条的头）。 */
export function bgmBounds(events, eventId, fps = 24) {
  const list = events || [];
  const self = list.find((item) => item && item.event_id === eventId);
  if (!self) return null;
  const start = Number(self.t0 || 0);
  const dur = Number(self.dur || 0);
  const end = start + dur;
  const eps = 0.5 / (Number(fps) > 0 ? Number(fps) : 24);
  let lo = 0;
  let hi = Number.POSITIVE_INFINITY;
  for (const other of list) {
    if (!other || other.event_id === eventId) continue;
    const o0 = Number(other.t0 || 0);
    const o1 = o0 + Number(other.dur || 0);
    if (o1 <= start + eps) lo = Math.max(lo, o1);
    if (o0 >= end - eps) hi = Math.min(hi, o0);
  }
  return { lo, hi, start, end, dur };
}

/** 转场时长的上界：前后两个剪段时长的较小值；锚点不是剪段时返回 0。 */
export function trnMaxDuration(units, event) {
  if (!event) return 0;
  const ref = typeof event.at === "string" ? event.at : event.target;
  const sorted = [...(units || [])].sort((a, b) => Number(a.t0 || 0) - Number(b.t0 || 0));
  const index = sorted.findIndex((unit) => String(unit.unit_id) === String(ref));
  if (index <= 0) return 0;
  const prev = Number(sorted[index - 1].dur || 0);
  const cur = Number(sorted[index].dur || 0);
  return Math.min(prev, cur);
}
