/* A02 v2 校验面板：结论 + 问题表。 */

import { el, clear } from "./dom.js";

function levelTone(level) {
  if (level === "error") return "err";
  if (level === "warn") return "warn";
  return "accent";
}

export function renderSchema(options) {
  const { bodyEl, data } = options;
  clear(bodyEl);

  const summary = el("div", { className: "chip-row" });
  summary.appendChild(
    el("span", {
      className: "tag",
      attrs: { "data-tone": data.ok ? "ok" : "err" },
      text: data.ok ? "通过" : "拒绝写入",
    })
  );
  summary.appendChild(el("span", { className: "chip", text: `${data.events} 条事件` }));
  summary.appendChild(el("span", { className: "chip", text: `${data.errors} 个 error` }));
  summary.appendChild(
    el("span", {
      className: "chip",
      text: `${(data.issues || []).filter((i) => i.level !== "error").length} 个 warn`,
    })
  );
  bodyEl.appendChild(summary);

  if (!data.issues || !data.issues.length) {
    bodyEl.appendChild(
      el("p", { className: "panel-sub", text: "A02 事件全部合规：in_s / out_s 齐全，幕界换曲合规。" })
    );
    return true;
  }

  const wrap = el("div", { className: "table-wrap" });
  const table = el("table", { className: "data-table" });
  const thead = el("thead");
  const headRow = el("tr");
  ["级别", "事件", "字段", "说明"].forEach((title) => headRow.appendChild(el("th", { text: title })));
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = el("tbody");
  data.issues.forEach((issue) => {
    const row = el("tr");
    const levelCell = el("td");
    levelCell.appendChild(
      el("span", { className: "tag", attrs: { "data-tone": levelTone(issue.level) }, text: issue.level })
    );
    row.appendChild(levelCell);
    row.appendChild(el("td", { className: "num-cell", text: issue.event_id || "—" }));
    row.appendChild(el("td", { text: issue.field || "—" }));
    row.appendChild(el("td", { text: issue.message }));
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  bodyEl.appendChild(wrap);
  return true;
}
