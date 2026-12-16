/* 检查器：V01 / 只读轨展示字段；A02 / KFN / TRN 渲染可编辑表单（提交走 controller）。
 * 只用 createElement / textContent，不拼 HTML（S6-04 安全扫描）。
 */

import { el, clear } from "./dom.js";
import { num, seconds } from "./format.js";
import {
  FIELD_LABELS,
  KFN_KINDS,
  TRN_KINDS,
  buildPatch,
  eventTimeOf,
  trnMaxDuration,
} from "./edit/events.js";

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

const EDITABLE_TRACKS = ["bgm", "kfn", "trn"];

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

function row(labelText, control, hint) {
  const wrap = el("div", { className: "editor-row" });
  wrap.appendChild(el("span", { className: "editor-label", text: labelText }));
  wrap.appendChild(control);
  if (hint) wrap.appendChild(el("span", { className: "editor-hint", text: hint }));
  return wrap;
}

function numberInput(field, value, options = {}) {
  const input = el("input", {
    className: "editor-input",
    attrs: { type: "number", step: options.step || "0.001", "data-field": field },
  });
  input.value = value === undefined || value === null ? "" : String(value);
  if (options.min !== undefined) input.min = String(options.min);
  if (options.max !== undefined) input.max = String(options.max);
  return input;
}

function selectInput(field, value, options) {
  const select = el("select", { className: "editor-input", attrs: { "data-field": field } });
  options.forEach((option) => {
    const node = el("option", { text: option, attrs: { value: option } });
    if (option === value) node.selected = true;
    select.appendChild(node);
  });
  if (!options.includes(value)) {
    const node = el("option", { text: `${value}（非白名单）`, attrs: { value: value } });
    node.selected = true;
    select.appendChild(node);
  }
  return select;
}

function message() {
  const node = el("p", { className: "editor-msg", attrs: { role: "status" } });
  node.dataset.kind = "idle";
  return node;
}

function showMessage(node, kind, text) {
  node.dataset.kind = kind;
  node.textContent = text;
}

async function submit(node, promise) {
  showMessage(node, "busy", "写回中…");
  const result = await promise;
  if (result && result.ok) showMessage(node, "ok", "已写回，可 Ctrl/⌘+Z 撤销");
  else showMessage(node, "err", (result && result.error) || "写回失败");
  return result;
}

function formFor({ track, item, event, editor, units, msg }) {
  const form = el("form", { className: "editor-form" });
  const bind = (key, input, extra = {}) => {
    const initial = input.value;
    input.addEventListener("change", () => {
      if (input.value === initial) return;
      const values = { [key]: input.value };
      const { ok, patch, error } = buildPatch([key], values);
      if (!ok) {
        showMessage(msg, "err", error);
        input.value = initial;
        return;
      }
      submit(msg, editor.updateEvent(track, item.event_id, patch, `${item.event_id} ${key}`)).then((result) => {
        if (!result || !result.ok) input.value = initial;
      });
    });
    form.appendChild(row(FIELD_LABELS[key] || key, input, extra.hint));
  };

  if (track === "bgm") {
    bind("in_s", numberInput("in_s", event.in_s, { min: 0 }), { hint: "源入点，随裁头一起走" });
    bind("out_s", numberInput("out_s", event.out_s, { min: 0 }), { hint: "源出点，dur = out_s - in_s" });
    bind("gain", numberInput("gain", event.gain, { min: 0, max: 1 }), { hint: "0.0–1.0" });
    bind("fade_in_s", numberInput("fade_in_s", event.fade_in_s, { min: 0 }), { hint: "≤ dur" });
    bind("fade_out_s", numberInput("fade_out_s", event.fade_out_s, { min: 0 }), { hint: "≤ dur；<1s 需 hard_cut" });
    form.appendChild(
      row(
        "当前铺放",
        el("span", { className: "editor-static", text: `${seconds(event.t0, 2)} – ${seconds(Number(event.t0 || 0) + Number(event.dur || 0), 2)} · dur ${seconds(event.dur, 2)}` })
      )
    );
    return form;
  }

  if (track === "kfn") {
    const select = selectInput("kind", event.kind, KFN_KINDS);
    const initialKind = select.value;
    select.addEventListener("change", () => {
      if (select.value === initialKind) return;
      submit(msg, editor.updateEvent("kfn", item.event_id, { kind: select.value }, `${item.event_id} kind`)).then((result) => {
        if (!result || !result.ok) select.value = initialKind;
      });
    });
    form.appendChild(row("类型 kind", select));

    const time = eventTimeOf(event, units);
    const timeInput = numberInput("t0", time === null ? "" : Number(time.toFixed(3)), { min: 0 });
    const initialTime = timeInput.value;
    timeInput.addEventListener("change", () => {
      if (timeInput.value === initialTime || timeInput.value === "") return;
      const parsed = Number(timeInput.value);
      if (!Number.isFinite(parsed)) {
        showMessage(msg, "err", "时刻不是数字");
        timeInput.value = initialTime;
        return;
      }
      submit(msg, editor.moveEvent("kfn", item.event_id, parsed)).then((result) => {
        if (!result || !result.ok) timeInput.value = initialTime;
      });
    });
    form.appendChild(row("时刻（成片秒）", timeInput, { hint: typeof event.t === "number" ? "改显式 t" : "改绑剪段 + offset_s" }));

    if (typeof event.t !== "number") {
      bind("offset_s", numberInput("offset_s", event.offset_s, { min: 0 }), { hint: "≤ 落点剪段时长" });
    }
    if (event.dur !== undefined) {
      bind("dur", numberInput("dur", event.dur, { min: 0 }), { hint: "可选参数" });
    }
    form.appendChild(
      row(
        "落点",
        el("span", {
          className: "editor-static",
          text: `${event.at || event.target || "-"} · lens ${event.lens_id || "-"}`,
        })
      )
    );

    const remove = el("button", {
      className: "ghost-btn danger",
      text: "删除关键帧",
      attrs: { type: "button" },
    });
    remove.addEventListener("click", () => submit(msg, editor.removeEvent(event.event_id)));
    form.appendChild(remove);
    return form;
  }

  // TRN
  const select = selectInput("kind", event.kind, TRN_KINDS);
  const initialKind = select.value;
  select.addEventListener("change", () => {
    if (select.value === initialKind) return;
    submit(msg, editor.updateEvent("trn", item.event_id, { kind: select.value }, `${item.event_id} kind`)).then((result) => {
      if (!result || !result.ok) select.value = initialKind;
    });
  });
  form.appendChild(row("类型 kind", select));

  const limit = trnMaxDuration(units, event);
  bind("dur", numberInput("dur", event.dur, { min: 0 }), {
    hint: `≤ ${limit.toFixed(2)}s（前后剪段边界取小）；cut 必须为 0`,
  });
  form.appendChild(
    row("锚点", el("span", { className: "editor-static", text: `${event.at || event.target || "-"}（不裁 V01）` }))
  );
  return form;
}

export function renderInspector(options) {
  const { bodyEl, selection, editor } = options;
  clear(bodyEl);

  if (!selection) {
    bodyEl.appendChild(
      el("p", {
        className: "inspector-empty",
        text: "点时间轴上任一块，这里显示它的字段与原始 JSON。V01 拖拽编辑，A02/KFN/TRN 在右侧改字段。按 Esc 清除选择。",
      })
    );
    return;
  }

  const { track, label, item } = selection;
  const head = el("div", { className: "inspector-title" });
  head.appendChild(el("h3", { text: label || item.event_id || item.lens_id || "未命名" }));
  head.appendChild(el("span", { className: "track-tag", text: TRACK_TITLES[track] || track }));
  bodyEl.appendChild(head);

  if (EDITABLE_TRACKS.includes(track) && editor) {
    const event = editor.eventOf(track, item.event_id);
    if (event) {
      const msg = message();
      bodyEl.appendChild(formFor({ track, item, event, editor, units: editor.units, msg }));
      bodyEl.appendChild(msg);
    } else {
      bodyEl.appendChild(el("p", { className: "inspector-empty", text: "这条事件已不在当前文档里（可能刚被撤销/删除）。" }));
    }
  }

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
