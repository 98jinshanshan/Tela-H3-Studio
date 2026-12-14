/* 时间轴渲染：布局数学（纯函数）+ DOM 构建。
 * 约定：解析不出时刻的事件不画格子，只在行标签记 ⚠ 数。
 */

import { el, clear } from "./dom.js";
import { num, unresolvedSummary } from "./format.js";

export const TRACKS = [
  { key: "slots", label: "镜槽 · 四态", color: "var(--state-gated)" },
  { key: "v01", label: "V01 剪段", color: "var(--track-v01)" },
  { key: "kfn", label: "KFN 关键帧", color: "var(--track-kfn)" },
  { key: "fx", label: "FX 卡片", color: "var(--track-fx)" },
  { key: "trn", label: "TRN 转场", color: "var(--track-trn)" },
  { key: "flt", label: "FLT 滤镜", color: "var(--track-flt)" },
  { key: "narration", label: "A01 旁白", color: "var(--track-narration)" },
  { key: "bgm", label: "A02 BGM", color: "var(--track-bgm)" },
  { key: "beat_sfx", label: "A04 卡点", color: "var(--track-beat)" },
];

const MIN_CANVAS_WIDTH = 1240;
const MIN_BLOCK_PX = 3;
const TEXT_MIN_PX = 46;

export function rulerStep(duration) {
  if (duration > 600) return 120;
  if (duration > 240) return 60;
  if (duration > 120) return 30;
  return 10;
}

export function pxPerSecond(duration, minWidth = MIN_CANVAS_WIDTH) {
  const safe = Math.max(duration || 0, 1);
  return Math.max(minWidth / safe, 14);
}

export function blockGeometry(item, scale) {
  const left = (item.t0 || 0) * scale;
  const width = Math.max(MIN_BLOCK_PX, (item.dur || 0.4) * scale);
  return { left, width };
}

export function shouldShowText(width) {
  return width >= TEXT_MIN_PX;
}

export function slotColor(slot, stateColors) {
  return (stateColors && stateColors[slot.state]) || "var(--color-line-strong)";
}

function buildRuler(duration, scale, step) {
  const ruler = el("div", { className: "tl-ruler" });
  ruler.appendChild(el("div", { className: "tl-ruler-spacer", text: "轨道 / 秒" }));
  const track = el("div", { className: "tl-ruler-track" });
  track.style.width = `${Math.max(duration * scale, MIN_CANVAS_WIDTH)}px`;
  for (let t = 0; t <= duration + 0.001; t += step) {
    const tick = el("div", { className: "tl-tick" });
    tick.style.left = `${t * scale}px`;
    tick.appendChild(el("span", { text: `${Math.round(t)}s` }));
    track.appendChild(tick);
  }
  ruler.appendChild(track);
  return ruler;
}

function buildBlock(item, scale, options) {
  const { color, track, onSelect, selectedKey, text } = options;
  if (item.t0 === null || item.t0 === undefined) return null;
  const { left, width } = blockGeometry(item, scale);
  const label = text === undefined ? item.label || item.event_id || "" : text;
  const block = el("div", {
    className: "tl-block",
    attrs: { role: "button", tabindex: "0", title: `${label} @ ${num(item.t0, 2)}s` },
    dataset: { track, key: item.event_id || item.lens_id || `${track}-${item.t0}` },
  });
  block.style.setProperty("--block-color", color);
  block.style.left = `${left}px`;
  block.style.width = `${width}px`;
  if (shouldShowText(width)) {
    block.textContent = label;
  } else {
    block.dataset.compact = "true";
  }
  if (selectedKey && (item.event_id === selectedKey || item.lens_id === selectedKey)) {
    block.classList.add("is-selected");
  }
  if (onSelect) {
    const pick = () => onSelect({ track, label, item });
    block.addEventListener("click", pick);
    block.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        pick();
      }
    });
  }
  return block;
}

export function renderTimeline(options) {
  const { body, data, onSelect, selectedKey } = options;
  const duration = data.duration_s || 0;
  const available = Math.max((options.availableWidth || body.clientWidth || 0) - 112, 640);
  const scale = duration > 0 ? Math.max(available / duration, 14) : 16;
  const step = rulerStep(duration);
  const canvasWidth = Math.max(duration * scale, 900);

  const scroll = el("div", { className: "tl-scroll" });
  const canvas = el("div", { className: "tl-canvas" });
  canvas.appendChild(buildRuler(duration, scale, step));

  const rows = el("div", { className: "tl-rows" });
  const summary = { blocks: 0, unresolved: 0 };

  TRACKS.forEach((track) => {
    const items = (data.tracks && data.tracks[track.key]) || [];
    const stat = unresolvedSummary(items);
    summary.unresolved += stat.unresolved;

    const row = el("div", { className: "tl-row", dataset: { track: track.key } });
    const label = el("div", { className: "tl-row-label", text: track.label });
    const swatch = el("span", { className: "tl-row-swatch" });
    swatch.style.setProperty("--row-color", track.color);
    label.prepend(swatch);
    if (stat.unresolved) {
      label.appendChild(el("span", { className: "tl-label-warn", text: `⚠${stat.unresolved}` }));
    }
    row.appendChild(label);

    const lane = el("div", { className: "tl-track" });
    lane.style.width = `${canvasWidth}px`;
    lane.style.setProperty("--grid-step", `${step * scale}px`);

    if (!items.length) {
      lane.appendChild(el("span", { className: "tl-empty-row", text: "该轨无事件" }));
    }

    items.forEach((item) => {
      const color =
        track.key === "slots" ? slotColor(item, data.state_colors) : track.color;
      // 镜槽行承担镜号标识；V01 行与之逐段对齐，再标一遍镜号只会制造噪声
      const text =
        track.key === "slots" && item.lens_id
          ? `${item.lens_id} · ${item.state_label || item.state}`
          : track.key === "v01"
            ? ""
            : undefined;
      const block = buildBlock(item, scale, {
        color,
        track: track.key,
        onSelect,
        selectedKey,
        text,
      });
      if (block) {
        summary.blocks += 1;
        lane.appendChild(block);
      }
    });

    row.appendChild(lane);
    rows.appendChild(row);
  });

  canvas.appendChild(rows);
  scroll.appendChild(canvas);
  clear(body);
  body.appendChild(scroll);
  return summary;
}
