/* 屏 6 时间轴 v0（只读）——对应会话里的 renderTimeline + 音轨前置讨论稿。
 * 渲染约定：
 *   - 比例尺按全片时长等比铺开，最小 1200px，超出横向滚动；
 *   - 解析不出时刻的事件不画格子（不猜位置），只在行标签上记 ⚠ 数量并进 warn 区；
 *   - 点任一格子把该条原始 JSON 打到右侧详情，不做任何写回。
 */
(() => {
  "use strict";

  const TRACK_COLORS = {
    v01: "#3b4a63",
    kfn: "#4f8cff",
    fx: "#a56bff",
    trn: "#22b8cf",
    flt: "#5c6b82",
    narration: "#e0a53c",
    bgm: "#35c48a",
    beat_sfx: "#ef5f5f",
  };

  const state = {
    project: localStorage.getItem("recut.project") || "demo",
    timeline: null,
    pxPerSec: 16,
  };

  const $ = (id) => document.getElementById(id);

  async function api(path, retries = 2) {
    // 公网隧道（ssh 反代）偶发丢连接：失败后短暂退避重试，避免整页空白
    for (let attempt = 0; ; attempt += 1) {
      try {
        const res = await fetch(path, { headers: { Accept: "application/json" }, cache: "no-store" });
        if (!res.ok) throw new Error(`${path} → HTTP ${res.status}`);
        return await res.json();
      } catch (err) {
        if (attempt >= retries) throw err;
        await new Promise((r) => setTimeout(r, 300 * (attempt + 1)));
      }
    }
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function fmt(n, digits = 2) {
    return typeof n === "number" ? n.toFixed(digits) : "—";
  }

  /* ---------------- 顶部：项目 / 健康 ---------------- */

  async function loadProjects() {
    const data = await api("/api/projects");
    const select = $("project-select");
    select.innerHTML = "";
    (data.projects || []).forEach((p) => {
      const opt = el("option", "", `${p.project_id}${p.title ? " · " + p.title : ""}`);
      opt.value = p.project_id;
      if (p.project_id === state.project) opt.selected = true;
      select.appendChild(opt);
    });
    if (!data.projects?.length) {
      const opt = el("option", "", "（data/ 下没有项目）");
      opt.value = "";
      select.appendChild(opt);
    }
    select.onchange = () => {
      state.project = select.value;
      localStorage.setItem("recut.project", state.project);
      refreshAll();
    };
    if (data.projects?.length && !data.projects.some((p) => p.project_id === state.project)) {
      state.project = data.projects[0].project_id;
      select.value = state.project;
    }
  }

  async function loadHealth() {
    try {
      const health = await api("/api/health");
      const badge = $("badge-mode");
      const mode = health.deps?.mode || "unknown";
      badge.textContent = mode === "live" ? "Tela 在线" : "Tela DEGRADE_PASS";
      badge.className = "badge " + (mode === "live" ? "live" : "degrade");
      badge.title = health.deps?.tela?.error || "Tela 队列接口可用";
    } catch (err) {
      const badge = $("badge-mode");
      badge.textContent = "自检失败";
      badge.className = "badge err";
      badge.title = String(err);
    }
  }

  /* ---------------- 时间轴 ---------------- */

  function renderRuler(duration) {
    const ruler = $("ruler");
    ruler.innerHTML = "";
    const step = duration > 240 ? 60 : duration > 120 ? 30 : 10;
    for (let t = 0; t <= duration + 0.001; t += step) {
      const tick = el("div", "tick");
      tick.style.left = `${t * state.pxPerSec}px`;
      tick.appendChild(el("span", "", `${Math.round(t)}s`));
      ruler.appendChild(tick);
    }
  }

  function blockAt(row, item, color, opts = {}) {
    if (item.t0 === null || item.t0 === undefined) return null;
    const block = el("div", "block" + (opts.mini ? " mini" : ""), opts.text ?? item.label ?? "");
    block.style.left = `${item.t0 * state.pxPerSec}px`;
    block.style.width = `${Math.max(3, (item.dur || 0.4) * state.pxPerSec)}px`;
    block.style.background = color;
    block.title = `${item.label ?? ""} @ ${fmt(item.t0)}s`;
    block.onclick = () => showDetail(item, opts.trackName);
    row.appendChild(block);
    return block;
  }

  function renderTimeline(data) {
    state.timeline = data;
    const duration = data.duration_s || 0;
    state.pxPerSec = Math.max(1200 / Math.max(duration, 1), 14);

    $("badge-duration").textContent = `${fmt(duration, 2)}s · ${data.counts.slots_total} 镜`;
    renderRuler(duration);
    renderStats(data);
    renderLegend(data);
    renderWarnings(data);

    const rows = $("rows");
    rows.innerHTML = "";
    const width = Math.max(1200, duration * state.pxPerSec);

    const addRow = (name, labelText, items, color, opts = {}) => {
      const row = el("div", "row");
      const label = el("div", "row-label");
      const unresolved = items.filter((i) => i.t0 === null || i.t0 === undefined).length;
      label.textContent = labelText + (unresolved ? ` ⚠${unresolved}` : "");
      if (unresolved) label.style.color = "#f0a33c";
      const track = el("div", "row-track");
      track.style.width = `${width}px`;
      row.appendChild(label);
      row.appendChild(track);
      items.forEach((item) =>
        blockAt(track, item, typeof color === "function" ? color(item) : color, { ...opts, trackName: name })
      );
      rows.appendChild(row);
    };

    addRow("slots", "镜槽（四态）", data.tracks.slots, (s) => data.state_colors[s.state] || "#4b5563", { text: "" });
    // 镜槽格子补上镜号文本
    [...rows.children[0].querySelectorAll(".block")].forEach((block, idx) => {
      const slot = data.tracks.slots[idx];
      block.textContent = slot ? `${slot.lens_id}·${slot.state_label}` : "";
      block.title = slot ? `${slot.lens_id} ${slot.state_label}｜候选 ${slot.candidates}` : "";
    });

    addRow("v01", "V01 剪段", data.tracks.v01, TRACK_COLORS.v01, { mini: false });
    addRow("kfn", "KFN 关键帧", data.tracks.kfn, TRACK_COLORS.kfn, { mini: true });
    addRow("fx", "FX 卡片", data.tracks.fx, TRACK_COLORS.fx, { mini: true });
    addRow("trn", "TRN 转场", data.tracks.trn, TRACK_COLORS.trn, { mini: true });
    addRow("flt", "FLT 滤镜", data.tracks.flt, TRACK_COLORS.flt, { mini: true });
    addRow("narration", "A01 旁白", data.tracks.narration, TRACK_COLORS.narration, { mini: true });
    addRow("bgm", "A02 BGM", data.tracks.bgm, TRACK_COLORS.bgm, { mini: false });
    addRow(
      "beat_sfx",
      "A04 卡点",
      (data.tracks.beat_sfx || []).map((e) => ({ ...e, dur: 0.6 })),
      TRACK_COLORS.beat_sfx,
      { mini: true }
    );
  }

  function renderStats(data) {
    const wrap = $("slot-stats");
    wrap.innerHTML = "";
    ["pending", "in_progress", "gated", "selected"].forEach((key) => {
      const card = el("div", "stat" + (data.counts.slots[key] ? "" : " dim"));
      const dot = el("span", "dot");
      dot.style.background = data.state_colors[key];
      card.appendChild(dot);
      card.appendChild(el("span", "num", String(data.counts.slots[key] ?? 0)));
      card.appendChild(el("span", "lbl", data.state_labels[key] || key));
      wrap.appendChild(card);
    });
    const detail = el("div", "stat");
    detail.appendChild(el("span", "lbl", "事件"));
    detail.appendChild(el("span", "num", `${data.counts.kfn}/${data.counts.fx}/${data.counts.trn}/${data.counts.flt}`));
    detail.appendChild(el("span", "lbl", "KFN/FX/TRN/FLT"));
    wrap.appendChild(detail);
  }

  function renderLegend(data) {
    const legend = $("legend");
    legend.innerHTML = "";
    Object.entries(data.state_labels).forEach(([key, label]) => {
      const item = el("span");
      const dot = el("i");
      dot.style.background = data.state_colors[key];
      item.appendChild(dot);
      item.appendChild(document.createTextNode(label));
      legend.appendChild(item);
    });
  }

  function renderWarnings(data) {
    const box = $("warnings");
    const warnings = data.warnings || [];
    if (!warnings.length) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    box.innerHTML = "";
    box.appendChild(el("div", "", `诚实边界：${warnings.length} 条未解析/缺失（未猜测任何时间）`));
    const list = el("ul");
    warnings.slice(0, 8).forEach((w) => list.appendChild(el("li", "", `${w.code} · ${w.ref || "-"} · ${w.detail}`)));
    if (warnings.length > 8) list.appendChild(el("li", "", `… 其余 ${warnings.length - 8} 条`));
    box.appendChild(list);
  }

  function showDetail(item, trackName) {
    const box = $("detail");
    box.innerHTML = "";
    box.appendChild(el("h3", "", `${trackName || ""} · ${item.label || item.event_id || ""}`));
    const kv = el("div", "kv");
    kv.innerHTML = `<span>t0</span><b>${fmt(item.t0, 3)}s</b>`;
    box.appendChild(kv);
    const kvDur = el("div", "kv");
    kvDur.innerHTML = `<span>dur</span><b>${fmt(item.dur, 3)}s</b>`;
    box.appendChild(kvDur);
    if (item.state) {
      const kvState = el("div", "kv");
      kvState.innerHTML = `<span>state</span><b>${item.state_label}（${item.state}）</b>`;
      box.appendChild(kvState);
      const kvCand = el("div", "kv");
      kvCand.innerHTML = `<span>ledger 候选</span><b>${item.candidates}</b>`;
      box.appendChild(kvCand);
    }
    box.appendChild(el("pre", "", JSON.stringify(item, null, 2)));
  }

  /* ---------------- BGM 入点建议 ---------------- */

  function renderBgmCandidates(data) {
    const panel = $("bgm-panel");
    panel.innerHTML = "";
    $("bgm-note").textContent = data.note || "";
    if (!data.acts?.length) {
      panel.appendChild(el("p", "muted", data.note || "没有幕结构，或曲库特征为空。"));
      return;
    }
    data.acts.forEach((act) => {
      const card = el("div", "act-card");
      const head = el("div", "act-head");
      head.appendChild(el("b", "", `${act.act_id} ${act.act_name || ""}`));
      head.appendChild(el("span", "", `${act.act_role || "-"} · ${fmt(act.t0, 1)}s → ${fmt(act.t0 + act.dur, 1)}s`));
      head.appendChild(el("span", "", `目标能量 ${act.target_curve.map((v) => v.toFixed(2)).join(" / ")}`));
      card.appendChild(head);

      if (!act.proposals.length) card.appendChild(el("p", "muted", "该幕无候选（曲库太短或全部越界）。"));
      act.proposals.forEach((p, idx) => {
        const row = el("div", "cand");
        row.appendChild(el("span", "score", `${p.score.toFixed(3)}`));
        row.appendChild(el("span", "", `${idx === 0 ? "◈ " : ""}${p.track_key} · ${fmt(p.in_s, 2)}s→${fmt(p.out_s, 2)}s`));
        const snap = p.snap?.to_section != null ? "结构吸附" : p.snap?.to_beat != null ? "拍点吸附" : "未吸附";
        row.appendChild(el("span", "path", snap));
        row.appendChild(el("span", "path", `first_beat ${fmt(p.beat_ref?.first_beat, 2)}`));
        row.title = JSON.stringify(p, null, 2);
        card.appendChild(row);
      });
      if (act.baseline) {
        const row = el("div", "cand baseline");
        row.appendChild(el("span", "score", "—"));
        row.appendChild(el("span", "", act.baseline.note));
        row.appendChild(el("span", "", ""));
        row.appendChild(el("span", "", "gain 0"));
        card.appendChild(row);
      }
      panel.appendChild(card);
    });
  }

  /* ---------------- A04 卡点 ---------------- */

  function renderSfx(data) {
    const panel = $("sfx-panel");
    panel.innerHTML = "";
    const grid = data.beat_grid || {};
    $("sfx-note").textContent = grid.beat_count
      ? `拍格 ${grid.tempo_bpm} BPM / ${grid.beat_count} 拍 · 起点 ${fmt(grid.first_beat, 2)}s`
      : "无 BGM 拍格：全部按 off-beat 放置";

    if (!data.events.length) {
      panel.appendChild(el("p", "muted", data.note || "画面侧没有可映射的事件。"));
      return;
    }
    const wrap = el("div", "scroll-x");
    const table = el("table", "flat");
    table.innerHTML = `<thead><tr>
      <th>event</th><th>类</th><th>画面 t</th><th>onset</th><th>峰值补偿</th>
      <th>route</th><th>拍位偏差</th><th>素材</th></tr></thead>`;
    const tbody = el("tbody");
    data.events.forEach((e) => {
      const tr = el("tr");
      tr.appendChild(el("td", "", e.event_id));
      tr.appendChild(el("td", "", e.class));
      tr.appendChild(el("td", "", fmt(e.visual_t, 2)));
      tr.appendChild(el("td", "", fmt(e.onset_t, 2)));
      tr.appendChild(el("td", "", `${fmt(e.peak_comp_s, 3)}s`));
      const tdRoute = el("td");
      tdRoute.appendChild(el("span", `tag ${e.route}`, e.route));
      tr.appendChild(tdRoute);
      tr.appendChild(el("td", "", e.beat_pos ? `${fmt(e.beat_pos.delta_ms, 0)}ms` : "—"));
      tr.appendChild(el("td", "", e.sfx_id || "（待补/V2A）"));
      tr.title = JSON.stringify(e, null, 2);
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    panel.appendChild(wrap);

    const foot = el("p", "muted");
    foot.textContent = `稀疏化压制 ${data.suppressed.length} 条；需试听 ${data.needs_review.length} 条。${data.note || ""}`;
    panel.appendChild(foot);
    if (data.suppressed.length) {
      const list = el("ul", "muted");
      data.suppressed.slice(0, 5).forEach((s) => list.appendChild(el("li", "", `${s.src_event} · ${s.reason}`)));
      panel.appendChild(list);
    }
  }

  /* ---------------- A02 schema ---------------- */

  function renderSchema(data) {
    const panel = $("schema-panel");
    panel.innerHTML = "";
    const head = el("p");
    head.appendChild(el("span", `tag ${data.ok ? "beat" : "err"}`, data.ok ? "通过" : "拒绝写入"));
    head.appendChild(document.createTextNode(` ${data.events} 条事件 · ${data.errors} 个 error`));
    panel.appendChild(head);
    if (!data.issues.length) {
      panel.appendChild(el("p", "muted", "A02 全部合规。"));
      return;
    }
    const wrap = el("div", "scroll-x");
    const table = el("table", "flat");
    table.innerHTML = `<thead><tr><th>级别</th><th>事件</th><th>字段</th><th>说明</th></tr></thead>`;
    const tbody = el("tbody");
    data.issues.forEach((i) => {
      const tr = el("tr");
      const tdLevel = el("td");
      tdLevel.appendChild(el("span", `tag ${i.level === "error" ? "err" : "free"}`, i.level));
      tr.appendChild(tdLevel);
      tr.appendChild(el("td", "", i.event_id || "-"));
      tr.appendChild(el("td", "", i.field || "-"));
      tr.appendChild(el("td", "", i.message));
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    wrap.appendChild(table);
    panel.appendChild(wrap);
  }

  /* ---------------- 启动 ---------------- */

  async function refreshAll() {
    if (!state.project) return;
    const q = `?project=${encodeURIComponent(state.project)}`;
    const results = await Promise.allSettled([
      api(`/api/timeline${q}`),
      api(`/api/bgm/candidates${q}`),
      api(`/api/sfx/place${q}`),
      api(`/api/schema/a02${q}`),
    ]);
    const [timeline, bgm, sfx, schema] = results;
    if (timeline.status === "fulfilled") renderTimeline(timeline.value);
    else $("warnings").hidden = true;
    if (bgm.status === "fulfilled") renderBgmCandidates(bgm.value);
    if (sfx.status === "fulfilled") renderSfx(sfx.value);
    if (schema.status === "fulfilled") renderSchema(schema.value);
  }

  async function boot() {
    await loadHealth();
    try {
      await loadProjects();
      await refreshAll();
    } catch (err) {
      $("detail").textContent = String(err);
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
