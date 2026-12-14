/* DOM 工具：只用 createElement / textContent，杜绝 innerHTML 拼接。 */

export function el(tag, options = {}) {
  const node = document.createElement(tag);
  const { className, text, attrs, dataset, style, children } = options;
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  if (attrs) {
    Object.entries(attrs).forEach(([key, value]) => {
      if (value === undefined || value === null || value === false) return;
      node.setAttribute(key, value === true ? "" : String(value));
    });
  }
  if (dataset) {
    Object.entries(dataset).forEach(([key, value]) => {
      if (value === undefined || value === null) return;
      node.dataset[key] = String(value);
    });
  }
  if (style) {
    Object.entries(style).forEach(([key, value]) => {
      if (value === undefined || value === null) return;
      node.style.setProperty(key, String(value));
    });
  }
  (children || []).forEach((child) => {
    if (child === undefined || child === null) return;
    node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
  });
  return node;
}

export function clear(node) {
  if (node) node.replaceChildren();
  return node;
}

export function qs(selector, scope = document) {
  return scope.querySelector(selector);
}

export function setPanelState(panelEl, state) {
  if (panelEl) panelEl.dataset.state = state;
}

/** 统一的状态块：loading / empty / error 三态共用一套结构。 */
export function stateBlock(kind, options = {}) {
  const { title, detail, action, target } = options;
  const block = el("div", { className: "state-block", attrs: { "data-kind": kind } });

  if (kind === "loading") {
    const skeleton = el("div", { className: "skeleton" });
    skeleton.appendChild(el("div", { className: "skeleton-line" }));
    skeleton.appendChild(el("div", { className: "skeleton-line" }));
    skeleton.appendChild(el("div", { className: "skeleton-line" }));
    block.appendChild(skeleton);
    return block;
  }

  block.appendChild(el("p", { className: "state-title", text: title || (kind === "error" ? "加载失败" : "暂无数据") }));
  if (detail) block.appendChild(el("p", { className: "state-detail", text: detail }));
  if (action) {
    block.appendChild(
      el("button", {
        className: "ghost-btn",
        text: action,
        attrs: { type: "button", "data-action": "retry", "data-target": target || "" },
      })
    );
  }
  return block;
}

export function renderBody(bodyEl, panelState, node) {
  if (!bodyEl) return;
  clear(bodyEl);
  bodyEl.appendChild(node);
  const panel = bodyEl.closest("[data-panel]");
  setPanelState(panel, panelState);
}
