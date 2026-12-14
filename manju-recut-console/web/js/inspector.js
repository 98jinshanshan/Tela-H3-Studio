/* 检查器：把选中块的字段与原始 JSON 结构化展示（纯 textContent）。 */

import { el, clear } from "./dom.js";
import { num, seconds } from "./format.js";

const TRACK_TITLES = {
  slots: "镜槽",
  v01: "V01 剪段",
  kfn: "KFN 关键帧",
  fx: "FX 卡片",
  trn: "TRN 转场",
  flt: "FLT 滤镜",
  narration: "A01 旁白",
  bgm: "A02 BGM",
  beat_sfx: "A04 卡点",
};

function pairsFor(item) {
  const pairs = [];
  if (item.lens_id) pairs.push(["镜号", item.lens_id]);
  if (item.event_id) pairs.push(["事件", item.event_id]);
  if (item.t0 !== undefined) pairs.push(["t0", seconds(item.t0, 3)]);
  if (item.dur !== undefined) pairs.push(["时长", seconds(item.dur, 3)]);
  if (item.state) pairs.push(["状态", `${item.state_label || item.state}（${item.state}）`]);
  if (item.candidates !== undefined) pairs.push(["ledger 候选", String(item.candidates)]);
  const meta = item.meta || {};
  if (meta.at) pairs.push(["落点 at", meta.at]);
  if (meta.target) pairs.push(["target", meta.target]);
  if (meta.in_s !== undefined) pairs.push(["in_s", seconds(meta.in_s, 3)]);
  if (meta.out_s !== undefined) pairs.push(["out_s", seconds(meta.out_s, 3)]);
  if (meta.gain !== undefined) pairs.push(["gain", num(meta.gain, 2)]);
  if (meta.kind) pairs.push(["kind", meta.kind]);
  if (meta.text) pairs.push(["文本", meta.text]);
  return pairs;
}

export function renderInspector(options) {
  const { bodyEl, selection } = options;
  clear(bodyEl);

  if (!selection) {
    bodyEl.appendChild(
      el("p", {
        className: "inspector-empty",
        text: "点时间轴上任一块，这里显示它的字段与原始 JSON。按 Esc 清除选择。",
      })
    );
    return;
  }

  const { track, label, item } = selection;
  const head = el("div", { className: "inspector-title" });
  head.appendChild(el("h3", { text: label || item.event_id || item.lens_id || "未命名" }));
  head.appendChild(el("span", { className: "track-tag", text: TRACK_TITLES[track] || track }));
  bodyEl.appendChild(head);

  const list = el("dl", { className: "kv-list" });
  pairsFor(item).forEach(([key, value]) => {
    list.appendChild(el("dt", { text: key }));
    list.appendChild(el("dd", { text: value }));
  });
  bodyEl.appendChild(list);

  const raw = el("details", { className: "raw-block" });
  raw.appendChild(el("summary", { text: "原始 JSON" }));
  raw.appendChild(el("pre", { text: JSON.stringify(item, null, 2) }));
  bodyEl.appendChild(raw);
}
