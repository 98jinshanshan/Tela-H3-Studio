/* 屏 5 音效库：sfx-kit 只读筛选 + 试听 + 建议落点。
 * 纯函数可被 node:test 直接导入；DOM 只在 renderSfxKit 调用时创建。
 */

import { el, clear } from "./dom.js";
import { num, seconds } from "./format.js";

export function filterEntries(entries, filters = {}) {
  const list = Array.isArray(entries) ? entries : [];
  const category = (filters.category || "").trim();
  const query = (filters.query || "").trim().toLowerCase();
  const tag = (filters.tag || "").trim().toLowerCase();
  const minDuration = Number.isFinite(filters.minDuration) ? filters.minDuration : null;
  const maxDuration = Number.isFinite(filters.maxDuration) ? filters.maxDuration : null;
  const fit = Number.isFinite(filters.fit) ? filters.fit : null;

  return list.filter((entry) => {
    if (category && entry.category !== category) return false;
    if (minDuration !== null && Number(entry.duration) < minDuration) return false;
    if (maxDuration !== null && Number(entry.duration) > maxDuration) return false;
    if (query) {
      const blob = [
        entry.id,
        entry.category,
        ...(entry.tags || []),
        ...(entry.use_for || []),
        ...(entry.avoid_for || []),
      ]
        .join(" ")
        .toLowerCase();
      if (!blob.includes(query)) return false;
    }
    if (tag && !(entry.tags || []).some((item) => String(item).toLowerCase().includes(tag))) return false;
    if (fit !== null) {
      const span = entry.fits_seconds;
      if (!Array.isArray(span) || span.length !== 2) return false;
      if (fit < Number(span[0]) || fit > Number(span[1])) return false;
    }
    return true;
  });
}

/** `at = moment − sync.at`；非法输入返回 null，不猜。 */
export function suggestedAt(moment, syncAt) {
  const m = Number(moment);
  const s = Number(syncAt);
  if (!Number.isFinite(m) || !Number.isFinite(s)) return null;
  return m - s;
}

function numberOrNull(raw) {
  if (raw === "" || raw === null || raw === undefined) return null;
  const value = Number(raw);
  return Number.isFinite(value) ? value : null;
}

function filterField(labelText, control) {
  return el("label", { className: "kit-filter", children: [el("span", { text: labelText }), control] });
}

export function renderSfxKit(options) {
  const { bodyEl, data, getPlayhead } = options;
  clear(bodyEl);

  const entries = (data && data.entries) || [];
  if (!entries.length) {
    bodyEl.appendChild(
      el("div", {
        className: "state-block",
        attrs: { "data-kind": "empty" },
        children: [
          el("p", { className: "state-title", text: "音效库为空" }),
          el("p", { className: "state-detail", text: "检查 docs/sfx_kit/sounds.index.json 是否存在，或点重试。" }),
        ],
      })
    );
    return false;
  }

  const categories = (data && data.categories) || [];
  const categorySelect = el("select", { className: "kit-input", attrs: { "aria-label": "按分类筛选" } });
  categorySelect.appendChild(el("option", { text: "全部分类" }));
  categorySelect.firstChild.value = "";
  categories.forEach((category) => {
    const option = el("option", { text: category });
    option.value = category;
    categorySelect.appendChild(option);
  });

  const searchInput = el("input", {
    className: "kit-input",
    attrs: { type: "search", placeholder: "搜索 id / 标签 / 用途", "aria-label": "搜索音效" },
  });
  const minInput = el("input", {
    className: "kit-input kit-input-num",
    attrs: { type: "number", min: "0", step: "0.01", placeholder: "最短秒", "aria-label": "最短时长" },
  });
  const maxInput = el("input", {
    className: "kit-input kit-input-num",
    attrs: { type: "number", min: "0", step: "0.01", placeholder: "最长秒", "aria-label": "最长时长" },
  });
  const fitInput = el("input", {
    className: "kit-input kit-input-num",
    attrs: { type: "number", min: "0", step: "0.01", placeholder: "适合时长", "aria-label": "适合画面时长" },
  });
  const resetButton = el("button", { className: "ghost-btn", text: "重置", attrs: { type: "button" } });

  const toolbar = el("div", {
    className: "kit-toolbar",
    children: [
      filterField("分类", categorySelect),
      filterField("搜索", searchInput),
      filterField("时长", el("span", { className: "kit-range", children: [minInput, el("span", { text: "–" }), maxInput] })),
      filterField("适配", fitInput),
      resetButton,
    ],
  });

  const player = el("audio", { className: "kit-player", attrs: { controls: true, preload: "none" } });
  const suggestion = el("p", {
    className: "kit-suggestion",
    text: "选中一条音效后，显示「建议落点 = 当前播放头 − sync.at」；只读，不写 A04。",
  });
  const recomputeButton = el("button", {
    className: "ghost-btn",
    text: "按播放头重算",
    attrs: { type: "button", disabled: true },
  });
  const audioBar = el("div", { className: "kit-audio-bar", children: [player, recomputeButton] });

  const table = el("table", { className: "data-table kit-table" });
  const thead = el("thead");
  const headRow = el("tr");
  ["id", "分类", "时长", "sync.at", "旁白下压", "素材", "试听"].forEach((title) => {
    headRow.appendChild(el("th", { text: title }));
  });
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = el("tbody");
  table.appendChild(tbody);
  const wrap = el("div", { className: "table-wrap" });
  wrap.appendChild(table);

  const countLine = el("p", { className: "panel-sub kit-count" });
  let selected = null;

  function currentFilters() {
    return {
      category: categorySelect.value,
      query: searchInput.value,
      minDuration: numberOrNull(minInput.value),
      maxDuration: numberOrNull(maxInput.value),
      fit: numberOrNull(fitInput.value),
    };
  }

  function updateSuggestion() {
    if (!selected) {
      suggestion.textContent = "选中一条音效后，显示「建议落点 = 当前播放头 − sync.at」；只读，不写 A04。";
      recomputeButton.disabled = true;
      return;
    }
    const moment = Number(getPlayhead ? getPlayhead() : 0);
    const syncAt = selected.sync && selected.sync.at;
    const at = suggestedAt(moment, syncAt);
    if (at === null) {
      suggestion.textContent = `${selected.id} 缺少合法 sync.at 或播放头非法，无法计算落点。`;
      recomputeButton.disabled = true;
      return;
    }
    suggestion.textContent =
      `建议落点 = 当前播放头 ${seconds(moment, 2)} − sync.at ${seconds(syncAt, 3)} ` +
      `= ${seconds(at, 3)}（只读，不写 A04）`;
    recomputeButton.disabled = false;
  }

  function selectEntry(entry) {
    selected = entry;
    tbody.querySelectorAll("tr.is-selected").forEach((node) => node.classList.remove("is-selected"));
    const row = tbody.querySelector(`tr[data-id="${entry.id}"]`);
    if (row) row.classList.add("is-selected");
    updateSuggestion();
  }

  function playEntry(entry) {
    if (!entry.audio || !entry.audio.exists) return;
    player.src = `/api/sfx/kit/audio/${encodeURIComponent(entry.id)}`;
    player.play().catch(() => {
      suggestion.textContent = `无法试听 ${entry.id}：素材未下载或浏览器不支持。`;
    });
  }

  function renderRows() {
    const filtered = filterEntries(entries, currentFilters());
    clear(tbody);
    if (!filtered.length) {
      const row = el("tr");
      const cell = el("td", { attrs: { colspan: "7" } });
      cell.appendChild(
        el("div", {
          className: "state-block",
          attrs: { "data-kind": "empty" },
          children: [
            el("p", { className: "state-title", text: "没有匹配的音效" }),
            el("p", { className: "state-detail", text: "放宽分类/时长/搜索条件，或点重置。" }),
          ],
        })
      );
      row.appendChild(cell);
      tbody.appendChild(row);
    } else {
      filtered.forEach((entry) => {
        const row = el("tr", { dataset: { id: entry.id } });
        row.appendChild(el("td", { text: entry.id }));
        row.appendChild(el("td", { text: entry.category }));
        row.appendChild(el("td", { className: "num-cell", text: seconds(entry.duration, 3) }));
        row.appendChild(el("td", { className: "num-cell", text: num(entry.sync && entry.sync.at, 3) }));
        row.appendChild(el("td", { className: "num-cell", text: num(entry.under_voiceover_db, 0) + " dB" }));
        const audioCell = el("td");
        audioCell.appendChild(
          el("span", {
            className: "tag",
            attrs: { "data-tone": entry.audio && entry.audio.exists ? "ok" : "warn" },
            text: entry.audio && entry.audio.exists ? "ready" : "missing",
          })
        );
        row.appendChild(audioCell);
        const actionCell = el("td");
        const playButton = el("button", {
          className: "ghost-btn",
          text: "试听",
          attrs: {
            type: "button",
            disabled: !(entry.audio && entry.audio.exists),
            title: entry.audio && entry.audio.exists ? "播放 8 秒内试听" : "素材未下载：python3 tools/fetch_sfx_kit.py",
          },
        });
        playButton.addEventListener("click", (event) => {
          event.stopPropagation();
          playEntry(entry);
        });
        actionCell.appendChild(playButton);
        row.appendChild(actionCell);
        row.title = [entry.id, ...(entry.use_for || []), ...(entry.avoid_for || [])].join("\n");
        row.addEventListener("click", () => selectEntry(entry));
        tbody.appendChild(row);
        if (selected && selected.id === entry.id) row.classList.add("is-selected");
      });
    }
    countLine.textContent = `显示 ${filtered.length}/${entries.length} 条 · 素材 ready ${entries.filter((e) => e.audio && e.audio.exists).length}/${entries.length}`;
  }

  [categorySelect, searchInput, minInput, maxInput, fitInput].forEach((control) => {
    control.addEventListener("input", renderRows);
    control.addEventListener("change", renderRows);
  });
  resetButton.addEventListener("click", () => {
    categorySelect.value = "";
    searchInput.value = "";
    minInput.value = "";
    maxInput.value = "";
    fitInput.value = "";
    renderRows();
  });
  recomputeButton.addEventListener("click", updateSuggestion);

  bodyEl.appendChild(toolbar);
  bodyEl.appendChild(countLine);
  bodyEl.appendChild(audioBar);
  bodyEl.appendChild(suggestion);
  bodyEl.appendChild(wrap);
  renderRows();
  return true;
}
