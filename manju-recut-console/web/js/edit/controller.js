/* V01 剪辑轨交互控制器：拖拽状态机 + 像素吸附 + trim 手柄 + 框选 + 快捷键 + undo/redo。
 *
 * 语义参考 Editroom（按行为重写，不翻译代码）：
 *   Zone/Drag 状态机      UI/TimelineCanvas.swift:70-105 / 599-662
 *   move / trim 预览      :818-951 / 996-1065
 *   像素吸附              :350-361
 *   undo 合并             Model/EditorModel.swift:195-200 / 988-1033
 */

import { describeError } from "../api.js";
import { applyTimelineCommand } from "./commands.js";
import { History } from "./history.js";
import { SNAP_PX, clampEdge, collectSnapTargets, quantize, snapDelta } from "./snap.js";
import { bgmBounds, eventTimeOf } from "./events.js";

const V01 = "timeline/V01_cuts.json";
const B4 = "timeline/B4_events.json";
const A02 = "timeline/A02_bgm.json";
const DRAG_THRESHOLD_PX = 3;
const HANDLE_PX = 8;
const TYPING_TAGS = ["INPUT", "TEXTAREA", "SELECT"];
const EVENT_TRACKS = ["bgm", "kfn"];

function unitsOf(docs) {
  const list = docs && docs[V01] && Array.isArray(docs[V01].units) ? docs[V01].units : [];
  return list.slice().sort((a, b) => Number(a.t0) - Number(b.t0));
}

function unitEnd(unit) {
  return Number(unit.t0) + Number(unit.dur);
}

export class TimelineEditor {
  constructor({ project, fps = 24, fetchImpl = null, onTimeline = null, onStatus = null, onSelection = null, onHistory = null }) {
    this.project = project;
    this.fps = Number(fps) > 0 ? Number(fps) : 24;
    this.fetchImpl = fetchImpl;
    this.onTimeline = onTimeline;
    this.onStatus = onStatus;
    this.onSelection = onSelection;
    this.onHistory = onHistory;

    this.history = new History();
    this.selection = new Set();
    this.eventSelection = null;
    this.playhead = 0;
    this.docs = null;
    this.revision = null;
    this.units = [];
    this.unitMap = new Map();
    this.drag = null;
    this.busy = false;
    this.abort = null;
    this.lastError = null;
    this.lastResult = null;
  }

  get frame() {
    return 1 / this.fps;
  }

  /* ---------------- 事件（A02 / KFN / TRN） ---------------- */

  /** 某条事件轨的原始事件数组（直接来自 docs，不做派生）。 */
  eventsOf(track) {
    const doc = (this.docs || {})[track === "bgm" ? A02 : B4];
    if (!doc) return [];
    const list = track === "bgm" ? doc.events : doc[track];
    return Array.isArray(list) ? list : [];
  }

  eventOf(track, eventId) {
    return this.eventsOf(track).find((event) => event && event.event_id === eventId) || null;
  }

  /** 当前选中事件（供检查器/Delete 键使用）。 */
  selectEvent(track, eventId) {
    this.eventSelection = track && eventId ? { track, eventId } : null;
  }

  /* ---------------- 数据 ---------------- */

  setData({ docs, revision, timeline }, { resetHistory = false } = {}) {
    this.docs = docs || null;
    this.revision = revision || null;
    this.units = unitsOf(docs);
    this.unitMap = new Map(this.units.map((unit) => [String(unit.unit_id), unit]));
    if (timeline && Number(timeline.fps) > 0) this.fps = Number(timeline.fps);
    if (resetHistory || !this.history.current()) this.history.reset(this.docs);
    this.selection = new Set([...this.selection].filter((id) => this.unitMap.has(id)));
    if (this.eventSelection && !this.eventOf(this.eventSelection.track, this.eventSelection.eventId)) {
      this.eventSelection = null;
    }
    this.onHistory?.(this.history);
  }

  /* ---------------- 挂载 ---------------- */

  attach({ body, layout }) {
    if (!body || !layout) return;
    this.abort?.abort();
    this.abort = new AbortController();
    const signal = this.abort.signal;
    this.scale = layout.scale;

    this.canvas = body.querySelector(".tl-canvas");
    this.lanes = {};
    for (const track of ["v01", ...EVENT_TRACKS]) {
      const lane = body.querySelector(`.tl-row[data-track="${track}"] .tl-track`);
      if (!lane) continue;
      this.lanes[track] = lane;
      lane.addEventListener("pointerdown", (event) => this.onPointerDown(event, track), { signal });
    }
    this.lane = this.lanes.v01 || this.lanes.bgm || this.lanes.kfn;
    if (!this.canvas || !this.lane) return;

    this.buildOverlays(this.canvas);
    document.addEventListener("pointermove", (event) => this.onPointerMove(event), { signal });
    document.addEventListener("pointerup", (event) => this.onPointerUp(event), { signal });
    document.addEventListener("keydown", (event) => this.onKeyDown(event), { signal });

    const ruler = body.querySelector(".tl-ruler-track");
    if (ruler) {
      ruler.addEventListener("pointerdown", (event) => {
        this.setPlayhead(this.timeAt(event.clientX));
        event.preventDefault();
      }, { signal });
    }

    this.refreshSelection();
    this.drawPlayhead();
  }

  buildOverlays(canvas) {
    const make = (className) => {
      const node = document.createElement("div");
      node.className = className;
      node.hidden = true;
      canvas.appendChild(node);
      return node;
    };
    this.snapEl = make("tl-snapline");
    this.playheadEl = make("tl-playhead");
    this.marqueeEl = make("tl-marquee");
    this.bubbleEl = make("tl-bubble");
  }

  /* ---------------- 坐标 ---------------- */

  timeAt(clientX) {
    if (!this.lane) return 0;
    const rect = this.lane.getBoundingClientRect();
    return Math.max(0, (clientX - rect.left) / this.scale);
  }

  canvasPoint(clientX, clientY) {
    const rect = this.canvas.getBoundingClientRect();
    return { x: clientX - rect.left, y: clientY - rect.top };
  }

  setPlayhead(time) {
    const value = quantize(Math.max(0, Number(time) || 0), this.fps);
    this.playhead = value === null ? 0 : value;
    this.drawPlayhead();
  }

  drawPlayhead() {
    if (!this.playheadEl || !this.lane) return;
    const laneRect = this.lane.getBoundingClientRect();
    const canvasRect = this.canvas.getBoundingClientRect();
    this.playheadEl.hidden = false;
    this.playheadEl.style.left = `${laneRect.left - canvasRect.left + this.playhead * this.scale}px`;
  }

  showSnapTarget(time) {
    if (!this.snapEl) return;
    if (time === null || time === undefined) {
      this.snapEl.hidden = true;
      return;
    }
    const laneRect = this.lane.getBoundingClientRect();
    const canvasRect = this.canvas.getBoundingClientRect();
    this.snapEl.hidden = false;
    this.snapEl.style.left = `${laneRect.left - canvasRect.left + time * this.scale}px`;
  }

  showBubble(text, clientX, clientY) {
    if (!this.bubbleEl) return;
    const point = this.canvasPoint(clientX, clientY);
    this.bubbleEl.hidden = false;
    this.bubbleEl.textContent = text;
    this.bubbleEl.style.left = `${point.x + 12}px`;
    this.bubbleEl.style.top = `${point.y - 26}px`;
  }

  hideTransient() {
    if (this.snapEl) this.snapEl.hidden = true;
    if (this.bubbleEl) this.bubbleEl.hidden = true;
    if (this.marqueeEl) this.marqueeEl.hidden = true;
  }

  /* ---------------- 选中 ---------------- */

  refreshSelection() {
    if (!this.lane) return;
    this.lane.querySelectorAll(".tl-block[data-unit-id]").forEach((node) => {
      node.classList.toggle("is-selected", this.selection.has(node.dataset.unitId));
    });
    this.onSelection?.([...this.selection]);
  }

  clearSelection() {
    this.selection = new Set();
    this.refreshSelection();
  }

  select(ids, additive = false) {
    const next = additive ? new Set(this.selection) : new Set();
    for (const id of ids) {
      if (!this.unitMap.has(id)) continue;
      if (additive && next.has(id)) next.delete(id);
      else next.add(id);
    }
    this.selection = next;
    this.refreshSelection();
  }

  /* ---------------- 指针 ---------------- */

  onPointerDown(event, track = "v01") {
    if (this.busy || event.button !== 0) return;
    const block = event.target.closest(".tl-block");

    if (!block) {
      if (track !== "v01") return;
      const laneRect = this.lane.getBoundingClientRect();
      this.drag = {
        mode: "marquee",
        startX: event.clientX,
        startY: event.clientY,
        laneRect,
        base: event.shiftKey ? new Set(this.selection) : new Set(),
      };
      event.preventDefault();
      return;
    }

    const eventTrack = block.dataset.eventTrack;
    if (eventTrack) {
      this.startEventDrag(event, block, eventTrack);
      return;
    }

    const unitId = block.dataset.unitId;
    if (!unitId) return;
    const unit = this.unitMap.get(unitId);
    if (!unit) return;
    const rect = block.getBoundingClientRect();
    const zone = event.clientX - rect.left <= HANDLE_PX ? "head" : rect.right - event.clientX <= HANDLE_PX ? "tail" : "body";

    if (zone === "body") {
      if (event.shiftKey) this.select([unitId], true);
      else if (!this.selection.has(unitId)) this.select([unitId]);
      this.drag = {
        mode: "pending",
        unitId,
        unit: { ...unit },
        block,
        startX: event.clientX,
        startTime: this.timeAt(event.clientX),
      };
    } else {
      if (!this.selection.has(unitId)) this.select([unitId]);
      this.drag = {
        mode: zone === "head" ? "trim-head" : "trim-tail",
        unitId,
        unit: { ...unit },
        block,
        startX: event.clientX,
        startTime: this.timeAt(event.clientX),
        edge: zone,
      };
    }
    event.preventDefault();
  }

  /** A02 / KFN 的拖拽起点：BGM 有左右手柄，KFN 只有块体。 */
  startEventDrag(event, block, track) {
    const eventId = block.dataset.eventId;
    const raw = this.eventOf(track, eventId);
    if (!raw) return;
    const rect = block.getBoundingClientRect();
    let mode = "move";
    if (track === "bgm") {
      const zone = event.clientX - rect.left <= HANDLE_PX ? "head" : rect.right - event.clientX <= HANDLE_PX ? "tail" : "body";
      mode = zone === "body" ? "move" : `trim-${zone}`;
    }
    this.eventSelection = { track, eventId };
    this.drag = {
      track,
      mode,
      eventId,
      block,
      startX: event.clientX,
      startTime: this.timeAt(event.clientX),
      origT0: track === "bgm" ? Number(raw.t0 || 0) : eventTimeOf(raw, this.units),
      origDur: Number(raw.dur || 0),
    };
    event.preventDefault();
  }

  onPointerMove(event) {
    const drag = this.drag;
    if (!drag || this.busy) return;
    const dx = event.clientX - drag.startX;

    if (drag.track) {
      this.previewEvent(drag, event, dx);
      return;
    }

    if (drag.mode === "pending") {
      if (Math.abs(dx) < DRAG_THRESHOLD_PX) return;
      drag.mode = "move";
    }
    if (drag.mode === "move") this.previewMove(drag, event, dx);
    else if (drag.mode === "trim-head" || drag.mode === "trim-tail") this.previewTrim(drag, event, dx);
    else if (drag.mode === "marquee") this.previewMarquee(drag, event);
  }

  previewMove(drag, event, dx) {
    const raw = Math.max(0, Number(drag.unit.t0) + dx / this.scale);
    const targets = collectSnapTargets(
      this.units.filter((unit) => unit.unit_id !== drag.unitId),
      { playhead: this.playhead }
    );
    const snap = snapDelta([raw, raw + Number(drag.unit.dur)], targets, SNAP_PX / this.scale);
    const snapped = Math.max(0, raw + (snap ? snap.delta : 0));
    const next = quantize(snapped, this.fps);
    if (next === null) return;
    drag.newStart = next;
    drag.block.style.left = `${next * this.scale}px`;
    this.showSnapTarget(snap ? snap.target : null);
    this.showBubble(`${next.toFixed(2)}s`, event.clientX, event.clientY);
  }

  previewTrim(drag, event, dx) {
    const unit = drag.unit;
    const start = Number(unit.t0);
    const end = unitEnd(unit);
    const srcIn = Number(unit.src_in_s) || 0;
    const prevEnd = this.units
      .filter((other) => other.unit_id !== drag.unitId && unitEnd(other) <= start + 1e-9)
      .reduce((max, other) => Math.max(max, unitEnd(other)), 0);
    const nextStart = this.units
      .filter((other) => other.unit_id !== drag.unitId && Number(other.t0) >= end - 1e-9)
      .reduce((min, other) => Math.min(min, Number(other.t0)), Number.POSITIVE_INFINITY);

    const targets = collectSnapTargets(
      this.units.filter((other) => other.unit_id !== drag.unitId),
      { playhead: this.playhead }
    );
    const edge = drag.edge === "head" ? start : end;
    const raw = edge + dx / this.scale;
    const snap = snapDelta([raw], targets, SNAP_PX / this.scale);
    const wanted = quantize(raw + (snap ? snap.delta : 0), this.fps);
    if (wanted === null) return;

    if (drag.edge === "head") {
      const bounded = clampEdge(wanted, { lo: Math.max(prevEnd, start - srcIn), hi: end - this.frame });
      drag.newStart = bounded;
      drag.block.style.left = `${bounded * this.scale}px`;
      drag.block.style.width = `${Math.max(1, (end - bounded) * this.scale)}px`;
      this.showBubble(`时长 ${(end - bounded).toFixed(2)}s`, event.clientX, event.clientY);
    } else {
      const bounded = clampEdge(wanted, { lo: start + this.frame, hi: nextStart });
      drag.newEnd = bounded;
      drag.block.style.width = `${Math.max(1, (bounded - start) * this.scale)}px`;
      this.showBubble(`时长 ${(bounded - start).toFixed(2)}s`, event.clientX, event.clientY);
    }
    this.showSnapTarget(snap ? snap.target : null);
  }

  previewMarquee(drag, event) {
    const left = Math.min(drag.startX, event.clientX);
    const right = Math.max(drag.startX, event.clientX);
    const top = Math.min(drag.startY, event.clientY);
    const bottom = Math.max(drag.startY, event.clientY);
    const laneRect = drag.laneRect;
    const clipTop = Math.max(top, laneRect.top);
    const clipBottom = Math.min(bottom, laneRect.bottom);
    const start = this.canvasPoint(left, clipTop);
    const end = this.canvasPoint(right, Math.max(clipBottom, clipTop));
    this.marqueeEl.hidden = false;
    this.marqueeEl.style.left = `${start.x}px`;
    this.marqueeEl.style.top = `${start.y}px`;
    this.marqueeEl.style.width = `${Math.max(1, end.x - start.x)}px`;
    this.marqueeEl.style.height = `${Math.max(1, end.y - start.y)}px`;

    const hits = [];
    this.lane.querySelectorAll(".tl-block[data-unit-id]").forEach((node) => {
      const rect = node.getBoundingClientRect();
      if (rect.right > left && rect.left < right && rect.bottom > clipTop && rect.top < clipBottom) {
        hits.push(node.dataset.unitId);
      }
    });
    const ids = new Set(drag.base);
    for (const id of hits) ids.add(id);
    this.selection = ids;
    this.refreshSelection();
  }

  /** A02 / KFN 的拖拽预演：同一套吸附与帧量化，只有提交时的 op 不同。 */
  previewEvent(drag, event, dx) {
    if (drag.origT0 === null || drag.origT0 === undefined) return;
    if (drag.track === "bgm") {
      const bounds = bgmBounds(this.eventsOf("bgm"), drag.eventId, this.fps);
      if (!bounds) return;
      if (drag.mode === "move") {
        const targets = collectSnapTargets(this.units, { playhead: this.playhead });
        const raw = drag.origT0 + dx / this.scale;
        const snap = snapDelta([raw], targets, SNAP_PX / this.scale);
        const wanted = quantize(raw + (snap ? snap.delta : 0), this.fps);
        if (wanted === null) return;
        const hi = Number.isFinite(bounds.hi) ? bounds.hi - drag.origDur : Number.POSITIVE_INFINITY;
        const next = clampEdge(wanted, { lo: bounds.lo, hi });
        drag.newStart = next;
        drag.block.style.left = `${next * this.scale}px`;
        this.showSnapTarget(snap ? snap.target : null);
        this.showBubble(`${next.toFixed(2)}s`, event.clientX, event.clientY);
        return;
      }
      const edge = drag.mode === "trim-head" ? bounds.start : bounds.end;
      const raw = edge + dx / this.scale;
      const targets = collectSnapTargets(this.units, { playhead: this.playhead });
      const snap = snapDelta([raw], targets, SNAP_PX / this.scale);
      const wanted = quantize(raw + (snap ? snap.delta : 0), this.fps);
      if (wanted === null) return;
      if (drag.mode === "trim-head") {
        const bounded = clampEdge(wanted, {
          lo: Math.max(bounds.lo, bounds.start - Number(this.eventOf("bgm", drag.eventId)?.in_s || 0)),
          hi: bounds.end - this.frame,
        });
        drag.newStart = bounded;
        drag.block.style.left = `${bounded * this.scale}px`;
        drag.block.style.width = `${Math.max(1, (bounds.end - bounded) * this.scale)}px`;
        this.showBubble(`时长 ${(bounds.end - bounded).toFixed(2)}s`, event.clientX, event.clientY);
      } else {
        const bounded = clampEdge(wanted, { lo: bounds.start + this.frame, hi: bounds.hi });
        drag.newEnd = bounded;
        drag.block.style.width = `${Math.max(1, (bounded - bounds.start) * this.scale)}px`;
        this.showBubble(`时长 ${(bounded - bounds.start).toFixed(2)}s`, event.clientX, event.clientY);
      }
      this.showSnapTarget(snap ? snap.target : null);
      return;
    }

    const targets = collectSnapTargets(this.units, { playhead: this.playhead });
    const raw = Math.max(0, drag.origT0 + dx / this.scale);
    const snap = snapDelta([raw], targets, SNAP_PX / this.scale);
    const wanted = quantize(Math.max(0, raw + (snap ? snap.delta : 0)), this.fps);
    if (wanted === null) return;
    drag.newStart = wanted;
    drag.block.style.left = `${wanted * this.scale}px`;
    this.showSnapTarget(snap ? snap.target : null);
    this.showBubble(`${wanted.toFixed(2)}s`, event.clientX, event.clientY);
  }

  onPointerUp() {
    const drag = this.drag;
    this.drag = null;
    if (!drag) return;
    this.hideTransient();
    this.showSnapTarget(null);

    if (drag.track) {
      if (drag.mode === "move") {
        const to = drag.newStart;
        if (to === undefined || Math.abs(to - Number(drag.origT0)) < this.frame / 2) {
          this.resetEventBlock(drag);
          return;
        }
        const op = drag.track === "bgm" ? "move_bgm" : "move_kfn";
        this.execute([{ op, event_id: drag.eventId, to }], {
          label: `移动 ${drag.eventId} → ${to.toFixed(2)}s`,
          coalesceKey: `${op}:${drag.eventId}`,
        });
        return;
      }
      const to = drag.mode === "trim-head" ? drag.newStart : drag.newEnd;
      if (to === undefined) {
        this.resetEventBlock(drag);
        return;
      }
      this.execute([{ op: "trim_bgm", event_id: drag.eventId, edge: drag.mode === "trim-head" ? "head" : "tail", to }], {
        label: `${drag.mode === "trim-head" ? "裁头" : "裁尾"} ${drag.eventId} → ${to.toFixed(2)}s`,
        coalesceKey: `trim_bgm:${drag.eventId}:${drag.mode}`,
      });
      return;
    }

    if (drag.mode === "marquee" || drag.mode === "pending") return;
    if (drag.mode === "move") {
      const next = drag.newStart;
      if (next === undefined || Math.abs(next - Number(drag.unit.t0)) < this.frame / 2) {
        this.resetBlock(drag);
        return;
      }
      this.execute([{ op: "move", unit_id: drag.unitId, to: next }], {
        label: `移动 ${drag.unitId} → ${next.toFixed(2)}s`,
        coalesceKey: `move:${drag.unitId}`,
      });
      return;
    }
    const edge = drag.edge;
    const to = edge === "head" ? drag.newStart : drag.newEnd;
    const originalEdge = edge === "head" ? Number(drag.unit.t0) : unitEnd(drag.unit);
    if (to === undefined || Math.abs(to - originalEdge) < this.frame / 2) {
      this.resetBlock(drag);
      return;
    }
    this.execute([{ op: "trim", unit_id: drag.unitId, edge, to }], {
      label: `${edge === "head" ? "裁头" : "裁尾"} ${drag.unitId} → ${to.toFixed(2)}s`,
      coalesceKey: `trim:${drag.unitId}:${edge}`,
    });
  }

  resetBlock(drag) {
    if (!drag.block) return;
    drag.block.style.left = `${Number(drag.unit.t0) * this.scale}px`;
    drag.block.style.width = `${Number(drag.unit.dur) * this.scale}px`;
  }

  resetEventBlock(drag) {
    if (!drag.block || drag.origT0 === null || drag.origT0 === undefined) return;
    drag.block.style.left = `${Number(drag.origT0) * this.scale}px`;
    if (drag.origDur) drag.block.style.width = `${Math.max(1, drag.origDur * this.scale)}px`;
  }

  /* ---------------- 命令 ---------------- */

  async send(command) {
    return applyTimelineCommand({
      project: this.project,
      revision: this.revision,
      command,
      fetchImpl: this.fetchImpl,
    });
  }

  async execute(commands, { label = "编辑", coalesceKey = null, push = true } = {}) {
    if (this.busy) return false;
    this.busy = true;
    this.lastError = null;
    this.lastResult = null;
    try {
      let result = null;
      for (const command of commands) {
        result = await this.send(command);
        this.revision = result.revision;
      }
      if (!result) return false;
      this.docs = result.docs;
      this.units = unitsOf(this.docs);
      this.unitMap = new Map(this.units.map((unit) => [String(unit.unit_id), unit]));
      if (push) this.history.push(this.docs, coalesceKey);
      this.selection = new Set([...this.selection].filter((id) => this.unitMap.has(id)));
      this.lastResult = result;
      this.onHistory?.(this.history);
      this.onTimeline?.(result, label);
      return true;
    } catch (err) {
      this.lastError = describeError(err);
      this.onStatus?.({ kind: "err", text: describeError(err) });
      if (err && (err.status === 409 || err.code === "E_REVISION")) {
        this.onStatus?.({ kind: "warn", text: "数据已被别处改过，请刷新页面后重试" });
      }
      return false;
    } finally {
      this.busy = false;
    }
  }

  /** 检查器改时刻：BGM 走 move_bgm，KFN 走 move_kfn。 */
  async moveEvent(track, eventId, to) {
    const op = track === "bgm" ? "move_bgm" : track === "kfn" ? "move_kfn" : null;
    if (!op) return { ok: false, error: `该轨不支持拖时刻：${track}` };
    const ok = await this.execute([{ op, event_id: eventId, to }], {
      label: `${op} ${eventId} → ${Number(to).toFixed(2)}s`,
      coalesceKey: `${op}:${eventId}`,
    });
    return { ok, error: ok ? "" : this.lastError || "写回失败" };
  }

  /** 检查器「删除关键帧」。 */
  async removeEvent(eventId) {
    const ok = await this.execute([{ op: "delete_kfn", event_id: eventId }], {
      label: `删除 ${eventId}`,
    });
    if (ok) this.eventSelection = null;
    return { ok, error: ok ? "" : this.lastError || "删除失败" };
  }

  /** 检查器提交：返回 {ok, error} 让表单就地报错，而不是只刷状态条。 */
  async updateEvent(track, eventId, patch, label) {
    const op = { bgm: "update_bgm", kfn: "update_kfn", trn: "update_trn" }[track];
    if (!op) return { ok: false, error: `未知轨：${track}` };
    const ok = await this.execute([{ op, event_id: eventId, patch }], {
      label: label || `${op} ${eventId}`,
      coalesceKey: `${op}:${eventId}`,
    });
    return { ok, error: ok ? "" : this.lastError || "写回失败" };
  }

  /** 编辑栏「加关键帧」：在当前播放头所在剪段的段内偏移处加一个 push_in。 */
  async addKfnAtPlayhead() {
    const at = quantize(this.playhead, this.fps);
    if (at === null) return { ok: false, error: "播放头时刻非法" };
    const unit = this.units.filter(
      (item) => at >= Number(item.t0) - 1e-6 && at <= unitEnd(item) + 1e-6
    ).pop();
    if (!unit) {
      this.onStatus?.({ kind: "warn", text: `${at.toFixed(2)}s 处没有剪段，关键帧无处落点` });
      return { ok: false, error: "播放头不在任何剪段内" };
    }
    const offset = Math.max(0, Math.min(at - Number(unit.t0), Number(unit.dur)));
    const ok = await this.execute(
      [{ op: "add_kfn", event: { kind: "push_in", at: String(unit.unit_id), offset_s: offset } }],
      { label: `在 ${unit.unit_id} 新增关键帧` }
    );
    if (ok && this.lastResult && this.lastResult.summary) {
      this.eventSelection = { track: "kfn", eventId: String(this.lastResult.summary.event_id) };
    }
    return { ok, error: ok ? "" : this.lastError || "新增失败" };
  }

  /** Delete 键：选中 KFN 时删关键帧，否则 ripple 删剪段。 */
  async deleteSelection() {
    const selected = this.eventSelection;
    if (selected && selected.track === "kfn") {
      await this.execute([{ op: "delete_kfn", event_id: selected.eventId }], { label: `删除 ${selected.eventId}` });
      this.eventSelection = null;
      return;
    }
    await this.rippleDelete();
  }

  async undo() {
    const snapshot = this.history.undo();
    if (!snapshot) return;
    const ok = await this.execute([{ op: "restore", documents: snapshot }], { label: "撤销", push: false });
    if (!ok) this.history.redo();
    this.onHistory?.(this.history);
  }

  async redo() {
    const snapshot = this.history.redo();
    if (!snapshot) return;
    const ok = await this.execute([{ op: "restore", documents: snapshot }], { label: "重做", push: false });
    if (!ok) this.history.undo();
    this.onHistory?.(this.history);
  }

  async split() {
    const at = quantize(this.playhead, this.fps);
    if (at === null) return;
    const inside = (unit) => at > Number(unit.t0) + 1e-6 && at < unitEnd(unit) - 1e-6;
    const selected = this.units.filter((unit) => this.selection.has(String(unit.unit_id)) && inside(unit));
    const targets = selected.length ? selected : this.units.filter(inside);
    if (!targets.length) {
      this.onStatus?.({ kind: "warn", text: `${at.toFixed(2)}s 不在任何剪段内，无法分割` });
      return;
    }
    await this.execute(
      targets.map((unit) => ({ op: "split", unit_id: String(unit.unit_id), at })),
      { label: `分割 ${targets.length} 段 @ ${at.toFixed(2)}s` }
    );
  }

  async rippleDelete() {
    const selected = this.units.filter((unit) => this.selection.has(String(unit.unit_id)));
    const targets = selected.length ? selected : this.units.filter((unit) => this.playhead >= Number(unit.t0) && this.playhead < unitEnd(unit));
    if (!targets.length) {
      this.onStatus?.({ kind: "warn", text: "先选中要删除的剪段（或在播放头所在的段上按 Delete）" });
      return;
    }
    if (targets.length >= this.units.length) {
      this.onStatus?.({ kind: "err", text: "不能删掉全部剪段" });
      return;
    }
    await this.execute(
      targets.map((unit) => ({ op: "ripple_delete", unit_id: String(unit.unit_id) })),
      { label: `ripple 删除 ${targets.length} 段` }
    );
  }

  /* ---------------- 键盘 ---------------- */

  onKeyDown(event) {
    const tag = event.target && event.target.tagName ? event.target.tagName.toUpperCase() : "";
    if (TYPING_TAGS.includes(tag)) return;
    const meta = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();

    if (meta && key === "z") {
      event.preventDefault();
      if (event.shiftKey) this.redo();
      else this.undo();
      return;
    }
    if (meta && key === "y") {
      event.preventDefault();
      this.redo();
      return;
    }
    if (meta || event.altKey) return;

    switch (event.key) {
      case "Delete":
      case "Backspace":
        event.preventDefault();
        this.deleteSelection();
        break;
      case "s":
      case "S":
        event.preventDefault();
        this.split();
        break;
      case "Escape":
        this.clearSelection();
        break;
      case "ArrowLeft":
        event.preventDefault();
        this.setPlayhead(this.playhead - this.frame);
        break;
      case "ArrowRight":
        event.preventDefault();
        this.setPlayhead(this.playhead + this.frame);
        break;
      default:
        break;
    }
  }
}

/** 供 main.js 构造：fps / 回调都在这里统一注入。 */
export function createTimelineEditor(options) {
  return new TimelineEditor(options);
}

/** 给状态条用：把一次 apply 的结果压成一句人话。 */
export function summarizeResult(result) {
  const summary = (result && result.summary) || {};
  const warnings = (result && result.warnings) || [];
  const head = `${summary.op || "edit"} 完成`;
  if (!warnings.length) return head;
  return `${head} · ${warnings.length} 条锚点告警`;
}
