/* 像素吸附 + 帧量化：纯函数，不碰 DOM（对应 Editroom TimelineCanvas.swift:350-361）。 */

/** 吸附半径（像素）。8px 与 Editroom 默认一致。 */
export const SNAP_PX = 8;

/** 帧量化：floor(t*fps+0.5)/fps；与 recut/edit.py::quantize 同一实现。 */
export function quantize(t, fps) {
  const f = Number(fps) > 0 ? Number(fps) : 24;
  const value = Number(t);
  if (!Number.isFinite(value)) return null;
  return Math.round((Math.floor(value * f + 0.5) / f) * 1e6) / 1e6;
}

export function clamp(value, lo, hi) {
  return Math.min(Math.max(value, lo), hi);
}

/** 吸附目标：0 + 所有剪段两端 + 播放头 + 额外给出的时刻。 */
export function collectSnapTargets(units, options = {}) {
  const { playhead = null, extra = [] } = options;
  const out = [0];
  for (const unit of units || []) {
    const t0 = Number(unit.t0);
    const dur = Number(unit.dur);
    if (Number.isFinite(t0)) out.push(t0);
    if (Number.isFinite(t0) && Number.isFinite(dur)) out.push(t0 + dur);
  }
  if (Number.isFinite(playhead)) out.push(playhead);
  for (const value of extra) {
    if (Number.isFinite(value)) out.push(value);
  }
  return out;
}

/**
 * 在 candidates 里找离某个 target 最近、且差值在 threshold 秒内的一对。
 * @returns {{delta:number,target:number}|null}
 */
export function snapDelta(candidates, targets, thresholdSeconds) {
  if (!(thresholdSeconds > 0)) return null;
  let best = null;
  for (const candidate of candidates) {
    if (!Number.isFinite(candidate)) continue;
    for (const target of targets) {
      if (!Number.isFinite(target)) continue;
      const delta = target - candidate;
      if (Math.abs(delta) <= thresholdSeconds && (best === null || Math.abs(delta) < Math.abs(best.delta))) {
        best = { delta, target };
      }
    }
  }
  return best;
}

/** trim 时把边夹进合法区间（后端仍会再裁决一次）。 */
export function clampEdge(value, { lo, hi }) {
  const lower = Number.isFinite(lo) ? lo : 0;
  const upper = Number.isFinite(hi) ? hi : Number.POSITIVE_INFINITY;
  if (upper < lower) return lower;
  return clamp(value, lower, upper);
}
