/* A04 卡点音效面板：事件表 + 稀疏化/待试听摘要。 */

import { el, clear } from "./dom.js";
import { deltaMs, num, seconds } from "./format.js";

const ROUTE_TONE = { beat: "ok", free: "warn" };

export function renderSfx(options) {
  const { bodyEl, data } = options;
  clear(bodyEl);

  if (!data.events || !data.events.length) {
    bodyEl.appendChild(
      el("div", {
        className: "state-block",
        attrs: { "data-kind": "empty" },
        children: [
          el("p", { className: "state-title", text: "没有可映射的画面事件" }),
          el("p", { className: "state-detail", text: data.note || "画面侧 KFN / TRN / FX 为空时，A04 不会凭空造事件。" }),
        ],
      })
    );
    return false;
  }

  const grid = data.beat_grid || {};
  const wrap = el("div", { className: "table-wrap" });
  const table = el("table", { className: "data-table" });
  const thead = el("thead");
  const headRow = el("tr");
  ["事件", "类", "画面 t", "onset", "峰值补偿", "路由", "拍位偏差", "素材"].forEach((title) => {
    headRow.appendChild(el("th", { text: title }));
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = el("tbody");
  data.events.forEach((event) => {
    const row = el("tr");
    row.appendChild(el("td", { text: event.event_id }));
    row.appendChild(el("td", { text: event.class }));
    row.appendChild(el("td", { className: "num-cell", text: seconds(event.visual_t, 2) }));
    row.appendChild(el("td", { className: "num-cell", text: seconds(event.onset_t, 2) }));
    row.appendChild(el("td", { className: "num-cell", text: seconds(event.peak_comp_s, 3) }));

    const routeCell = el("td");
    routeCell.appendChild(
      el("span", {
        className: "tag",
        attrs: { "data-tone": ROUTE_TONE[event.route] || "accent" },
        text: event.route,
      })
    );
    row.appendChild(routeCell);

    row.appendChild(
      el("td", {
        className: "num-cell",
        text: event.beat_pos ? deltaMs(event.beat_pos.delta_ms) : "—",
      })
    );
    row.appendChild(el("td", { text: event.sfx_id || "（待补 / V2A）" }));
    row.title = JSON.stringify(event, null, 2);
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  bodyEl.appendChild(wrap);

  const suppressed = data.suppressed || [];
  const review = data.needs_review || [];
  bodyEl.appendChild(
    el("p", {
      className: "panel-sub",
      text:
        `拍格 ${grid.tempo_bpm ? `${num(grid.tempo_bpm, 1)} BPM / ${grid.beat_count} 拍` : "不可用（全部 off-beat）"}` +
        ` · 稀疏化压制 ${suppressed.length} 条 · 待试听 ${review.length} 条`,
    })
  );
  return true;
}
