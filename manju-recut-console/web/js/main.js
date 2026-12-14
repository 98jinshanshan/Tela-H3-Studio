/* 入口：装配面板、维护四态、处理重试与选择。
 * 面板状态契约（供 tools/s6_audit.py 检查）：
 *   [data-panel] 上必须有 data-state ∈ {loading, ready, empty, error}
 */

import { request, withProject, describeError } from "./api.js";
import { el, clear, stateBlock, setPanelState } from "./dom.js";
import { clock } from "./format.js";
import { renderTimeline } from "./timeline.js";
import { renderInspector } from "./inspector.js";
import { renderBgm } from "./bgm.js";
import { renderSfx } from "./sfx.js";
import { renderSchema } from "./schema.js";

const PROJECT_STORAGE_KEY = "recut.project";
const DEFAULT_PROJECT = "demo";

const dom = {
  kpi: document.getElementById("kpi"),
  health: document.getElementById("health"),
  healthText: document.getElementById("health-text"),
  projectSelect: document.getElementById("project-select"),
  notice: document.getElementById("notice"),
  noticeList: document.getElementById("notice-list"),
  legend: document.getElementById("legend"),
  timelineBody: document.getElementById("timeline-body"),
  timelineSub: document.getElementById("timeline-sub"),
  inspectorBody: document.getElementById("inspector-body"),
  inspectorClose: document.getElementById("inspector-close"),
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
  selection: null,
  timeline: null,
  pendingEvent: new URLSearchParams(window.location.search).get("event"),
};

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

function fillProjects(projects, failure) {
  const select = dom.projectSelect;
  clear(select);

  if (failure) {
    const option = el("option", { text: "（项目列表不可用）" });
    option.value = "";
    select.appendChild(option);
    select.disabled = true;
    return;
  }
  if (!projects.length) {
    const option = el("option", { text: "（data/ 下没有项目）" });
    option.value = "";
    select.appendChild(option);
    select.disabled = true;
    return;
  }

  select.disabled = false;
  projects.forEach((project) => {
    const option = el("option", {
      text: `${project.project_id}${project.title ? " · " + project.title : ""}`,
    });
    option.value = project.project_id;
    select.appendChild(option);
  });

  if (!projects.some((project) => project.project_id === state.project)) {
    state.project = projects[0].project_id;
  }
  select.value = state.project;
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
      state.timeline = data;
      renderKpi(data);
      renderLegend(data);
      renderWarnings(data);
      dom.timelineSub.textContent = `全片 ${clock(data.duration_s || 0)} · ${data.counts.slots_total} 镜 · 9 条轨 · 点任意块查看原始 JSON`;
      const summary = config.render({
        body: config.body,
        data,
        availableWidth: config.body.clientWidth,
        onSelect: applySelection,
        selectedKey: state.selection ? state.selection.item.event_id : null,
      });
      setPanelState(config.panel, "ready");
      dom.timelineSub.textContent += ` · ${summary.blocks} 块`;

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
  document.querySelector(".workspace").classList.add("has-selection");
  renderInspector({ bodyEl: dom.inspectorBody, selection });
  setPanelState(document.getElementById("panel-inspector"), "ready");
  dom.inspectorClose.hidden = false;
  syncUrl(key || null);
  redrawTimeline();
}

function clearSelection() {
  state.selection = null;
  document.querySelectorAll(".tl-block.is-selected").forEach((node) => node.classList.remove("is-selected"));
  document.querySelector(".workspace").classList.remove("has-selection");
  renderInspector({ bodyEl: dom.inspectorBody, selection: null });
  setPanelState(document.getElementById("panel-inspector"), "empty");
  dom.inspectorClose.hidden = true;
  syncUrl(null);
  redrawTimeline();
}

/** 容器宽度变化时按同一份数据重画，避免块位置与像素刻度脱节。 */
function redrawTimeline() {
  if (!state.timeline) return;
  renderTimeline({
    body: panels.timeline.body,
    data: state.timeline,
    availableWidth: panels.timeline.body.clientWidth,
    onSelect: applySelection,
    selectedKey: state.selection ? state.selection.item.event_id : null,
  });
}

/* ---------------- 事件绑定 ---------------- */

function bindEvents() {
  dom.projectSelect.addEventListener("change", () => {
    state.project = dom.projectSelect.value;
    if (state.project) localStorage.setItem(PROJECT_STORAGE_KEY, state.project);
    clearSelection();
    loadAll();
  });

  dom.inspectorClose.addEventListener("click", clearSelection);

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

  let projects = [];
  let failure = null;
  try {
    const data = await request("/api/projects");
    projects = data.projects || [];
  } catch (err) {
    failure = err;
  }

  fillProjects(projects, failure);

  if (failure) {
    await loadAll();
    return;
  }
  if (!projects.length) {
    setAllEmpty("把项目目录放进 data/<project_id>/ 后点「重试」。");
    return;
  }
  await loadAll();
}

document.addEventListener("DOMContentLoaded", boot);
