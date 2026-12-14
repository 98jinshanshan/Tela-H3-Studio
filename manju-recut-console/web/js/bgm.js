/* BGM 入点建议面板：幕 × 一行，候选压成 chip，避免 7 幕 × 4 行的长列表。 */

import { el, clear } from "./dom.js";
import { clock, energyHeights, num, seconds } from "./format.js";

function energyBars(curve) {
  const wrap = el("span", { className: "energy" });
  energyHeights(curve).forEach((height) => {
    const bar = el("span", { className: "energy-bar" });
    bar.style.height = `${height}%`;
    wrap.appendChild(bar);
  });
  return wrap;
}

function snapLabel(proposal) {
  if (proposal.snap && proposal.snap.to_section !== null && proposal.snap.to_section !== undefined) {
    return "结构吸附";
  }
  if (proposal.snap && proposal.snap.to_beat !== null && proposal.snap.to_beat !== undefined) {
    return "拍点吸附";
  }
  return "未吸附";
}

function candidateChip(proposal, rank) {
  const chip = el("span", { className: "chip", dataset: { rank: String(rank) } });
  chip.appendChild(el("span", { className: "chip-score", text: num(proposal.score, 3) }));
  chip.appendChild(el("span", { text: proposal.track_key }));
  chip.appendChild(
    el("span", {
      className: "chip-meta",
      text: `${num(proposal.in_s, 1)}→${num(proposal.out_s, 1)}`,
    })
  );
  chip.appendChild(el("span", { className: "chip-meta", text: snapLabel(proposal) }));
  if (rank === 1) chip.appendChild(el("span", { className: "tag", attrs: { "data-tone": "accent" }, text: "首选" }));
  return chip;
}

export function renderBgm(options) {
  const { bodyEl, data } = options;
  clear(bodyEl);

  if (!data.acts || !data.acts.length) {
    bodyEl.appendChild(
      el("div", {
        className: "state-block",
        attrs: { "data-kind": "empty" },
        children: [
          el("p", { className: "state-title", text: "没有幕结构或曲库特征" }),
          el("p", {
            className: "state-detail",
            text: data.note || "先把 project.json 的 acts 与 features/bgm_features.json 准备好。",
          }),
        ],
      })
    );
    return false;
  }

  const wrap = el("div", { className: "table-wrap" });
  const table = el("table", { className: "data-table" });
  const thead = el("thead");
  const headRow = el("tr");
  ["幕", "区间", "目标能量", "候选（按得分）", "无音乐基线"].forEach((title) => {
    headRow.appendChild(el("th", { text: title }));
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = el("tbody");
  data.acts.forEach((act) => {
    const row = el("tr");
    row.appendChild(el("td", { text: `${act.act_id} ${act.act_name || ""}` }));
    row.appendChild(
      el("td", {
        className: "num-cell",
        text: `${clock(act.t0)} → ${clock((act.t0 || 0) + (act.dur || 0))}`,
      })
    );
    const energyCell = el("td");
    energyCell.appendChild(energyBars(act.target_curve));
    row.appendChild(energyCell);

    const candCell = el("td");
    const chips = el("div", { className: "chip-row" });
    if (!act.proposals || !act.proposals.length) {
      chips.appendChild(el("span", { className: "chip", text: "无候选（曲库太短或全部越界）" }));
    } else {
      act.proposals.slice(0, 3).forEach((proposal, index) => {
        chips.appendChild(candidateChip(proposal, index + 1));
      });
    }
    candCell.appendChild(chips);
    row.appendChild(candCell);

    row.appendChild(
      el("td", {
        text: act.baseline ? "维持无 BGM（gain 0）" : "—",
        attrs: act.baseline ? { title: `本幕可不铺 BGM，时长 ${seconds(act.dur, 1)}` } : {},
      })
    );
    tbody.appendChild(row);
  });
  table.appendChild(tbody);
  wrap.appendChild(table);
  bodyEl.appendChild(wrap);

  bodyEl.appendChild(
    el("p", {
      className: "panel-sub",
      text: `共 ${data.act_count || data.acts.length} 幕 · ${data.track_count || 0} 首曲目入库 · 建议不写回，采纳需人闸`,
    })
  );
  return true;
}
