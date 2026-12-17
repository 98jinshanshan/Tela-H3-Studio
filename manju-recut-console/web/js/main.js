/* 入口：装配面板、维护四态、处理重试与选择。
 * 面板状态契约（供 tools/s6_audit.py 检查）：
 *   [data-panel] 上必须有 data-state ∈ {loading, ready, empty, error}
 */

import { request, withProject, describeError } from "./api.js";
import { el, clear, stateBlock, setPanelState } from "./dom.js";
import { clock } from "./format.js";
import { projectLabel, pickProjectId, describeProject } from "./projects.js";
import { renderTimeline } from "./timeline.js";
import { renderInspector } from "./inspector.js";
import { renderBgm } from "./bgm.js";
import { renderSfx } from "./sfx.js";
import { renderSfxKit } from "./sfx_kit.js";
import { renderSchema } from "./schema.js";
import { createTimelineEditor, summarizeResult } from "./edit/controller.js";

const PROJECT_STORAGE_KEY = "recut.project";
const DEFAULT_PROJECT = "demo";

const dom = {
  kpi: document.getElementById("kpi"),
  health: document.getElementById("health"),
  healthText: document.getElementById("health-text"),
  projectSelect: document.getElementById("project-select"),
  projectOpen: document.getElementById("project-open"),
  projectPathForm: document.getElementById("project-path-form"),
  projectPath: document.getElementById("project-path"),
  projectStatus: document.getElementById("project-status"),
  notice: document.getElementById("notice"),
  noticeList: document.getElementById("notice-list"),
  legend: document.getElementById("legend"),
  timelineBody: document.getElementById("timeline-body"),
  timelineSub: document.getElementById("timeline-sub"),
  inspectorBody: document.getElementById("inspector-body"),
  inspectorClose: document.getElementById("inspector-close"),
  editUndo: document.getElementById("edit-undo"),
  editRedo: document.getElementById("edit-redo"),
  editSplit: document.getElementById("edit-split"),
  editDelete: document.getElementById("edit-delete"),
  editAddKfn: document.getElementById("edit-add-kfn"),
  editStatus: document.getElementById("edit-status"),
  editBar: document.getElementById("edit-bar"),
};

const panels = {
  timeline: {
    title: "时间轴",
    path: "/api/timeline",
    panel: document.getElementById("panel-timeline"),
    body: document.getElementById("timeline-body"),
    render: renderTimeline,
  },
  bgm: {
    title: "BGM 入点建议",
    path: "/api/bgm/candidates",
    panel: document.getElementById("panel-bgm"),
    body: document.getElementById("bgm-body"),
    render: renderBgm,
  },
  sfx: {
    title: "A04 卡点音效",
    path: "/api/sfx/place",
    panel: document.getElementById("panel-sfx"),
    body: document.getElementById("sfx-body"),
    render: renderSfx,
  },
  sfxKit: {
    title: "音效库",
    path: "/api/sfx/kit",
    panel: document.getElementById("panel-sfx-kit"),
    body: document.getElementById("sfx-kit-body"),
    render: (options) =>
      renderSfxKit({ ...options, getPlayhead: () => (editor ? editor.playhead : 0) }),
  },
  schema: {
    title: "A02 v2 校验",
    path: "/api/schema/a02",
    panel: document.getElementById("panel-schema"),
    body: document.getElementById("schema-body"),
    render: renderSchema,
  },
};

const state = {
  project: localStorage.getItem(PROJECT_STORAGE_KEY) || DEFAULT_PROJECT,
  projects: [],
  selection: null,
  timeline: null,
  docs: null,
  revision: null,
  pendingEvent: new URLSearchParams(window.location.search).get("event"),
};

/** 时间轴编辑控制器：项目切换时重建（历史栈跟着项目走）。 */
let editor = null;

function ensureEditor(data) {
  if (!editor || editor.project !== state.project) {
    editor = createTimelineEditor({
      project: state.project,
      fps: (data && data.fps) || 24,
      onTimeline: onEditApplied,
      onStatus: setEditStatus,
      onHistory: syncHistoryButtons,
    });
  }
  return editor;
}

function setEditStatus({ kind = "idle", text = "" } = {}) {
  if (!dom.editStatus) return;
  dom.editStatus.dataset.kind = kind;
  dom.editStatus.textContent = text || (kind === "idle" ? "V01 / A02 / KFN / TRN 可编辑" : "");
}

function syncHistoryButtons(history) {
  if (dom.editUndo) dom.editUndo.disabled = !history.canUndo();
  if (dom.editRedo) dom.editRedo.disabled = !history.canRedo();
}

/** 一次成功写回之后：用后端返回的聚合结果整体刷新，避免前端自己算时间。 */
function onEditApplied(result, label) {
  state.timeline = result.timeline;
  state.docs = result.docs;
  state.revision = result.revision;
  paintTimeline(result.timeline);
  refreshInspector();
  const warnings = result.warnings || [];
  setEditStatus({
    kind: warnings.length ? "warn" : "ok",
    text: `${label || summarizeResult(result)} · ${warnings.length ? warnings.length + " 条锚点告警" : "已写回"}`,
  });
  if (warnings.length) renderWarnings({ ...result.timeline, warnings: [...(result.timeline.warnings || []), ...warnings] });
}

/** 写回/撤销之后用新文档重画检查器：选中项按 event_id 重新定位，没了就清空。 */
function refreshInspector() {
  if (!state.selection) return;
  const { track } = state.selection;
  const id = state.selection.item.event_id || state.selection.item.lens_id;
  const items = (state.timeline && state.timeline.tracks && state.timeline.tracks[track]) || [];
  const item = items.find((entry) => (entry.event_id || entry.lens_id) === id);
  if (!item) {
    clearSelection();
    return;
  }
  state.selection = { track, label: item.label || id, item };
  document.querySelector(".workspace").classList.add("has-selection");
  renderInspector({ bodyEl: dom.inspectorBody, selection: state.selection, editor });
  setPanelState(document.getElementById("panel-inspector"), "ready");
  dom.inspectorClose.hidden = false;
}

/** 深链：?event=<event_id|lens_id> 直接定位到某个块（可分享的排查链接）。 */
function findItemById(id) {
  if (!id || !state.timeline) return null;
  const tracks = state.timeline.tracks || {};
  for (const [track, items] of Object.entries(tracks)) {
    for (const item of items || []) {
      if (item.event_id === id || item.lens_id === id) {
        return { track, label: item.label || item.lens_id || id, item };
      }
    }
  }
  return null;
}

function syncUrl(eventId) {
  const url = new URL(window.location.href);
  if (eventId) url.searchParams.set("event", eventId);
  else url.searchParams.delete("event");
  window.history.replaceState(null, "", url.toString());
}

/* ---------------- 顶部：健康 / 项目 ---------------- */

async function loadHealth() {
  dom.health.dataset.state = "loading";
  dom.healthText.textContent = "检查中…";
  try {
    const health = await request("/api/health", { retries: 1, timeoutMs: 4000 });
    const mode = (health.deps && health.deps.mode) || "unknown";
    if (mode === "live") {
      dom.health.dataset.state = "ok";
      dom.healthText.textContent = "Tela 在线";
      dom.health.title = "Tela 队列接口可用";
    } else {
      dom.health.dataset.state = "degraded";
      dom.healthText.textContent = "Tela 未就绪（降级）";
      dom.health.title = (health.deps && health.deps.tela && health.deps.tela.error) || "DEGRADE_PASS";
    }
  } catch (err) {
    dom.health.dataset.state = "error";
    dom.healthText.textContent = "自检失败";
    dom.health.title = describeError(err);
  }
}

function fillProjects(projects, failure, current = null) {
  const select = dom.projectSelect;
  clear(select);
  state.projects = projects || [];

  if (failure) {
    const option = el("option", { text: "（项目列表不可用）" });
    option.value = "";
    select.appendChild(option);
    select.disabled = true;
    return;
  }
  if (!projects.length) {
    const option = el("option", { text: "（还没有项目，点「打开项目」）" });
    option.value = "";
    select.appendChild(option);
    select.disabled = true;
    return;
  }

  select.disabled = false;
  projects.forEach((project) => {
    const option = el("option", { text: projectLabel(project) });
    option.value = project.project_id;
    option.title = project.kind === "demo" ? "演示项目（data/ 下）" : project.path || "";
    select.appendChild(option);
  });

  const picked = pickProjectId(projects, { current, stored: state.project });
  if (picked) {
    state.project = picked;
    select.value = picked;
  }
}

function setProjectStatus(text, kind = "idle") {
  if (!dom.projectStatus) return;
  dom.projectStatus.dataset.kind = kind;
  dom.projectStatus.textContent = text || "";
  dom.projectStatus.title = text || "";
}

/** 项目列表刷新：后端 current 优先，其次本地记忆。 */
async function refreshProjects() {
  const data = await request("/api/projects", { retries: 1 });
  fillProjects(data.projects || [], null, data.current);
  return data;
}

/** 打开项目：桌面端走 pywebview 原生目录选择框；浏览器调试退回路径输入。 */
async function openProject() {
  const bridge = window.pywebview && window.pywebview.api;
  if (bridge && typeof bridge.select_project_folder === "function") {
    setProjectStatus("选择项目目录…");
    let path = null;
    try {
      path = await bridge.select_project_folder();
    } catch (err) {
      setProjectStatus(`目录选择失败：${describeError(err)}`, "error");
      return;
    }
    if (!path) {
      setProjectStatus("已取消选择");
      return;
    }
    await openProjectPath(path);
    return;
  }
  // 浏览器调试模式没有原生对话框：给一个绝对路径输入框兜底
  if (dom.projectPathForm) {
    dom.projectPathForm.hidden = false;
    dom.projectPath?.focus();
    setProjectStatus("浏览器模式：粘贴项目目录的绝对路径后回车");
  }
}

async function openProjectPath(path) {
  setProjectStatus("打开中…");
  try {
    const result = await request("/api/projects/open", {
      method: "POST",
      body: { path },
      retries: 1,
    });
    const project = result.project || {};
    state.project = project.project_id;
    localStorage.setItem(PROJECT_STORAGE_KEY, state.project);
    editor = null; // 历史栈按项目隔离
    clearSelection();
    await refreshProjects();
    if (dom.projectPathForm) dom.projectPathForm.hidden = true;
    setProjectStatus(`已打开 ${describeProject(project)}`, "ok");
    await loadAll();
  } catch (err) {
    setProjectStatus(`打开失败：${describeError(err)}`, "error");
  }
}

/* ---------------- KPI / 图例 / 告警 ---------------- */

function renderKpi(data) {
  clear(dom.kpi);
  const labels = data.state_labels || {};
  const colors = data.state_colors || {};
  const slots = (data.counts && data.counts.slots) || {};

  Object.keys(labels).forEach((key) => {
    const card = el("div", {
      className: "stat-card",
      dataset: { active: String(Boolean(slots[key])) },
      attrs: { title: `${labels[key]}：${slots[key] || 0} 镜` },
    });
    card.style.setProperty("--stat-color", colors[key] || "var(--color-line-strong)");
    card.appendChild(el("span", { className: "stat-dot" }));
    const body = el("span", { className: "stat-body" });
    body.appendChild(el("span", { className: "stat-value", text: String(slots[key] || 0) }));
    body.appendChild(el("span", { className: "stat-label", text: labels[key] }));
    card.appendChild(body);
    dom.kpi.appendChild(card);
  });

  const duration = el("div", { className: "meta-card" });
  duration.appendChild(el("span", { className: "meta-value", text: clock(data.duration_s || 0) }));
  duration.appendChild(el("span", { className: "meta-label", text: `全片时长 · ${data.counts.slots_total} 镜` }));
  dom.kpi.appendChild(duration);

  const events = el("div", { className: "meta-card" });
  const counts = data.counts || {};
  events.appendChild(
    el("span", {
      className: "meta-value",
      text: `${counts.kfn || 0}/${counts.fx || 0}/${counts.trn || 0}/${counts.flt || 0}`,
    })
  );
  events.appendChild(el("span", { className: "meta-label", text: "KFN / FX / TRN / FLT 事件" }));
  dom.kpi.appendChild(events);
}

function renderLegend(data) {
  clear(dom.legend);
  const labels = data.state_labels || {};
  const colors = data.state_colors || {};
  Object.keys(labels).forEach((key) => {
    const item = el("span", { className: "legend-item" });
    const dot = el("span", { className: "legend-dot" });
    dot.style.setProperty("--legend-color", colors[key] || "var(--color-line-strong)");
    item.appendChild(dot);
    item.appendChild(document.createTextNode(labels[key]));
    dom.legend.appendChild(item);
  });
}

function renderWarnings(data) {
  const warnings = data.warnings || [];
  if (!warnings.length) {
    dom.notice.hidden = true;
    return;
  }
  dom.notice.hidden = false;
  clear(dom.noticeList);
  warnings.slice(0, 6).forEach((warning) => {
    const item = el("li");
    item.appendChild(el("span", { className: "notice-code", text: warning.code }));
    item.appendChild(el("span", { text: `${warning.ref || "-"} · ${warning.detail}` }));
    dom.noticeList.appendChild(item);
  });
  if (warnings.length > 6) {
    const item = el("li");
    item.appendChild(el("span", { className: "notice-code", text: "…" }));
    item.appendChild(el("span", { text: `其余 ${warnings.length - 6} 条未展开` }));
    dom.noticeList.appendChild(item);
  }
}

/* ---------------- 面板装载 ---------------- */

function showPanelState(key, kind, extra = {}) {
  const config = panels[key];
  setPanelState(config.panel, kind);
  clear(config.body);
  config.body.appendChild(stateBlock(kind, extra));
}

/** 时间轴面板的唯一绘制入口：KPI / 图例 / 告警 / 轨道 / 编辑控制器一起对齐。 */
function paintTimeline(data, { resetHistory = false } = {}) {
  state.timeline = data;
  if (data.docs) state.docs = data.docs;
  if (data.revision) state.revision = data.revision;

  renderKpi(data);
  renderLegend(data);
  renderWarnings(data);
  dom.timelineSub.textContent = `全片 ${clock(data.duration_s || 0)} · ${data.counts.slots_total} 镜 · 9 条轨 · V01 拖拽/裁剪，A02 拖段/改入点，KFN 拖点/改参数，TRN 改类型时长`;
  const summary = panels.timeline.render({
    body: panels.timeline.body,
    data,
    availableWidth: panels.timeline.body.clientWidth,
    onSelect: applySelection,
    selectedKey: state.selection ? state.selection.item.event_id : null,
  });
  setPanelState(panels.timeline.panel, "ready");
  dom.timelineSub.textContent += ` · ${summary.blocks} 块`;

  const control = ensureEditor(data);
  control.setData({ docs: state.docs, revision: state.revision, timeline: data }, { resetHistory });
  control.attach({ body: panels.timeline.body, layout: summary });
  const editable = Boolean(data.edit && data.edit.enabled);
  if (dom.editBar) dom.editBar.hidden = !editable;
  return summary;
}

async function loadPanel(key) {
  const config = panels[key];
  if (!state.project) {
    showPanelState(key, "empty", { title: "没有选中项目", detail: "先在上方选择项目，或在 data/ 下放入项目目录。" });
    return;
  }

  setPanelState(config.panel, "loading");
  clear(config.body);
  config.body.appendChild(stateBlock("loading"));

  try {
    const data = await request(withProject(config.path, state.project));
    if (key === "timeline") {
      paintTimeline(data, { resetHistory: true });
      setEditStatus({ kind: "idle", text: `V01 / A02 / KFN / TRN 可编辑 · revision ${data.revision || "-"}` });

      if (state.pendingEvent) {
        const found = findItemById(state.pendingEvent);
        state.pendingEvent = null;
        if (found) applySelection(found);
      }
    } else {
      const filled = config.render({ bodyEl: config.body, data });
      setPanelState(config.panel, filled === false ? "empty" : "ready");
    }
  } catch (err) {
    showPanelState(key, "error", {
      title: `${config.title}加载失败`,
      detail: describeError(err),
      action: "重试",
      target: key,
    });
  }
}

async function loadAll() {
  await Promise.all(Object.keys(panels).map((key) => loadPanel(key)));
}

function setAllEmpty(message) {
  Object.keys(panels).forEach((key) => {
    showPanelState(key, "empty", { title: "没有可显示的数据", detail: message, action: "重试", target: key });
  });
  clear(dom.kpi);
  const placeholder = el("div", { className: "stat-card", dataset: { active: "false" } });
  placeholder.appendChild(el("span", { className: "stat-dot" }));
  const body = el("span", { className: "stat-body" });
  body.appendChild(el("span", { className: "stat-value", text: "—" }));
  body.appendChild(el("span", { className: "stat-label", text: "无项目" }));
  placeholder.appendChild(body);
  dom.kpi.appendChild(placeholder);
}

/* ---------------- 选择与检查器 ---------------- */

function applySelection(selection) {
  state.selection = selection;
  document.querySelectorAll(".tl-block.is-selected").forEach((node) => node.classList.remove("is-selected"));

  const item = selection.item || {};
  const key = item.event_id || item.lens_id;
  if (key) {
    document.querySelectorAll(".tl-block").forEach((node) => {
      if (node.dataset.key === String(key)) node.classList.add("is-selected");
    });
  }
  editor?.selectEvent(selection.track, selection.track === "kfn" ? item.event_id : null);
  document.querySelector(".workspace").classList.add("has-selection");
  renderInspector({ bodyEl: dom.inspectorBody, selection, editor });
  setPanelState(document.getElementById("panel-inspector"), "ready");
  dom.inspectorClose.hidden = false;
  syncUrl(key || null);
  redrawTimeline();
}

function clearSelection() {
  state.selection = null;
  editor?.selectEvent(null, null);
  document.querySelectorAll(".tl-block.is-selected").forEach((node) => node.classList.remove("is-selected"));
  document.querySelector(".workspace").classList.remove("has-selection");
  renderInspector({ bodyEl: dom.inspectorBody, selection: null, editor });
  setPanelState(document.getElementById("panel-inspector"), "empty");
  dom.inspectorClose.hidden = true;
  syncUrl(null);
  redrawTimeline();
}

/** 容器宽度变化时按同一份数据重画，避免块位置与像素刻度脱节。 */
function redrawTimeline() {
  if (!state.timeline) return;
  const summary = renderTimeline({
    body: panels.timeline.body,
    data: state.timeline,
    availableWidth: panels.timeline.body.clientWidth,
    onSelect: applySelection,
    selectedKey: state.selection ? state.selection.item.event_id : null,
  });
  editor?.attach({ body: panels.timeline.body, layout: summary });
}

/* ---------------- 事件绑定 ---------------- */

function bindEvents() {
  dom.projectSelect.addEventListener("change", () => {
    state.project = dom.projectSelect.value;
    if (state.project) localStorage.setItem(PROJECT_STORAGE_KEY, state.project);
    editor = null; // 历史栈按项目隔离
    clearSelection();
    loadAll();
  });

  dom.projectOpen?.addEventListener("click", openProject);

  dom.projectPathForm?.addEventListener("submit", (event) => {
    event.preventDefault();
    const path = (dom.projectPath?.value || "").trim();
    if (!path) {
      setProjectStatus("请输入项目目录的绝对路径", "error");
      return;
    }
    openProjectPath(path);
  });

  dom.inspectorClose.addEventListener("click", clearSelection);

  dom.editUndo?.addEventListener("click", () => editor?.undo());
  dom.editRedo?.addEventListener("click", () => editor?.redo());
  dom.editSplit?.addEventListener("click", () => editor?.split());
  dom.editDelete?.addEventListener("click", () => editor?.deleteSelection());
  dom.editAddKfn?.addEventListener("click", async () => {
    const result = await editor?.addKfnAtPlayhead();
    if (!result || !result.ok) return;
    const eventId = editor?.eventSelection?.eventId;
    const item = ((state.timeline && state.timeline.tracks && state.timeline.tracks.kfn) || []).find(
      (entry) => entry.event_id === eventId
    );
    if (item) applySelection({ track: "kfn", label: item.label || eventId, item });
  });

  document.addEventListener("click", (event) => {
    const button = event.target.closest('[data-action="retry"]');
    if (!button) return;
    const target = button.dataset.target;
    if (target && panels[target]) {
      loadPanel(target);
    } else {
      loadAll();
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") clearSelection();
  });

  let resizeTimer = null;
  window.addEventListener("resize", () => {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => redrawTimeline(), 160);
  });
}

/* ---------------- 启动 ---------------- */

async function boot() {
  bindEvents();
  await loadHealth();

  let data = null;
  try {
    data = await refreshProjects();
  } catch (err) {
    fillProjects([], err);
    await loadAll();
    return;
  }

  if (!data.projects.length) {
    setAllEmpty("点上方「打开项目」选择本机十轨项目目录（V01_视频轨.json 所在目录）。");
    return;
  }
  await loadAll();
}

document.addEventListener("DOMContentLoaded", boot);
